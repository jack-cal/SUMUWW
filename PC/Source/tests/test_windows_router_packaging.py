import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest


builder = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'packaging' / 'build_windows.py'))


class WindowsRouterPackagingTests(unittest.TestCase):
    def test_quarantined_router_stops_packaging_before_files_are_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            bundle = Path(tmp) / 'bundle'
            routers = source / 'assets/privacy/windows'
            routers.mkdir(parents=True)
            manifest = {
                mode: {'file': name, 'sha256': hashlib.sha256(mode.encode()).hexdigest()}
                for mode, name in [('tor', 'arti.exe')]
            }
            (routers / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
            with self.assertRaisesRegex(FileNotFoundError, 'arti.exe'):
                builder['copy_distribution_files'](source, bundle)
            self.assertFalse(bundle.exists())

    def test_hash_mismatch_in_runtime_copy_stops_packaging(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            bundle = Path(tmp) / 'bundle'
            manifest = {
                mode: {'file': name, 'sha256': hashlib.sha256(mode.encode()).hexdigest()}
                for mode, name in [('tor', 'arti.exe')]
            }
            for root in (source, bundle / '_internal'):
                routers = root / 'assets/privacy/windows'
                routers.mkdir(parents=True)
                (routers / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
                for mode, entry in manifest.items():
                    (routers / entry['file']).write_bytes(mode.encode())
            (bundle / '_internal/assets/privacy/windows/arti.exe').write_bytes(b'changed')
            with self.assertRaisesRegex(RuntimeError, 'hash mismatch'):
                builder['copy_distribution_files'](source, bundle)
            self.assertFalse((bundle / 'run.cmd').exists())

