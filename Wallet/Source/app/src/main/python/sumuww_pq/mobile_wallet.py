"""Persist only an explicitly selected local wallet filename, never key material."""
from pathlib import Path
import os
import tempfile
from .crypto import canonical,parse,require

NAMES=('wallet.json','wallet-pq.json')
MARKER='mobile-wallet.json'

def selected(directory):
    path=Path(directory)/MARKER
    if not os.path.lexists(path):return NAMES[0]
    require(path.is_file() and not path.is_symlink() and path.stat().st_size<=256,'Invalid wallet selection')
    value=parse(path.read_bytes())
    require(type(value) is dict and set(value)=={'wallet'} and value['wallet'] in NAMES,'Invalid wallet selection')
    require((Path(directory)/value['wallet']).is_file(),'Selected wallet file is missing; restore its backup')
    return value['wallet']

def select(directory,name):
    require(name in NAMES,'Invalid wallet selection')
    directory=Path(directory);target=directory/name;path=directory/MARKER
    require(target.is_file() and not target.is_symlink(),'Selected wallet file is missing')
    require(not path.is_symlink(),'Invalid wallet selection')
    with tempfile.NamedTemporaryFile(dir=directory,prefix='.wallet-selection-',delete=False) as out:
        temp=Path(out.name)
        try:
            out.write(canonical({'wallet':name}));out.flush();os.fsync(out.fileno())
        except BaseException:temp.unlink(missing_ok=True);raise
    try:os.replace(temp,path)
    finally:temp.unlink(missing_ok=True)
