"""Build the distributable from explicit source files; never copy user data."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--node-source", type=Path, default=root.parent / "PC/Source")
    parser.add_argument("--node-archive", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    name = "SUMUWW-Exchange-" + project["version"]
    archive = output / (name + ".zip")
    if archive.exists():
        raise SystemExit("Output archive already exists; select a new output directory")
    core = args.node_source.resolve()
    with tempfile.TemporaryDirectory(prefix="sumuww-exchange-build-") as temp:
        stage = Path(temp) / name
        stage.mkdir()
        for filename in ("README.md", "config.example.json", "pyproject.toml"):
            shutil.copy2(root / filename, stage / filename)
        for dirname in ("sumuww_exchange", "tests", "examples"):
            for source in sorted((root / dirname).rglob("*.py")):
                if "__pycache__" not in source.parts:
                    destination = stage / source.relative_to(root)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
        version_file = (core / "VERSION.txt").read_bytes()
        version = next(line.removeprefix("pc-v") for line in version_file.decode().splitlines() if line.startswith("pc-v"))
        provenance = dict(node_version=version, files={})
        with zipfile.ZipFile(args.node_archive) as published:
            roots = [n[:-len("VERSION.txt")] for n in published.namelist() if n.rsplit("/",1)[-1]=="VERSION.txt"
                     and published.read(n).splitlines()==version_file.splitlines() and n[:-len("VERSION.txt")]+"sumuww/chain.py" in published.NameToInfo]
            if len(roots)!=1:
                raise ValueError("Expected one matching SUMUWW node source directory in the supplied archive")
            for source_dir, target_dir in ((core / "sumuww", "sumuww"), (core / "sumuww_integration", "sumuww_integration"),
                                           (core / "sumuww_pq","sumuww_pq")):
                for source in sorted(source_dir.glob("*.py")):
                    relative = source.relative_to(core).as_posix()
                    raw = published.read(roots[0] + relative)
                    if raw.replace(b"\r\n",b"\n") != source.read_bytes().replace(b"\r\n",b"\n"):
                        raise ValueError("Node source differs from the supplied release archive: " + relative)
                    target = stage / target_dir / source.name
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(raw)
                    provenance["files"][target.relative_to(stage).as_posix()] = hashlib.sha256(raw).hexdigest()
        shutil.copy2(core / "LICENSE", stage / "LICENSE")
        shutil.copy2(core / "requirements.txt", stage / "requirements-node.txt")
        # Include the full, unchanged node source for headless node deployment.
        node_dir = stage / "node-source"
        node_dir.mkdir()
        shutil.copy2(args.node_archive, node_dir / args.node_archive.name)
        provenance["node_source_archive_sha256"] = hashlib.sha256(args.node_archive.read_bytes()).hexdigest()
        (stage / "PROVENANCE.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
        subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--wheel-dir", str(stage / "wheels"), str(stage)], check=True)
        # setuptools output is excluded from the deliverable by explicit roots.
        allowed = {"sumuww_exchange", "sumuww", "sumuww_pq", "sumuww_integration", "tests", "examples", "node-source", "wheels"}
        files = [p for p in stage.rglob("*") if p.is_file() and "__pycache__" not in p.parts and
                 (len(p.relative_to(stage).parts) == 1 or p.relative_to(stage).parts[0] in allowed)]
        # The manifest covers exactly the distributed files, not build folders.
        sums = "".join(hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(stage).as_posix() + "\n" for p in sorted(files))
        manifest = stage / "SHA256SUMS.txt"
        manifest.write_text(sums, encoding="utf-8")
        files.append(manifest)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for source in sorted(files):
                z.write(source, name + "/" + source.relative_to(stage).as_posix())
        with zipfile.ZipFile(archive) as z:
            if z.testzip() is not None:
                raise ValueError("Archive validation failed")
        sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        (output / "SHA256SUMS.txt").write_text(sha + "  " + archive.name + "\n", encoding="utf-8")
        print(json.dumps(dict(archive=str(archive), sha256=sha, bytes=archive.stat().st_size, files=len(files))))


if __name__ == "__main__":
    main()
