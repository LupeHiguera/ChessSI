"""Stable launcher for a pinned local release. No imports from a checkout."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import sys


def select(root):
    manifest = json.loads((root/'active.json').read_bytes())
    commit = manifest['release']
    if not re.fullmatch('[a-f0-9]{40}',commit):
        raise ValueError('invalid release')
    directory = root/'releases'/commit
    if directory.resolve()!=directory:
        raise ValueError('unexpected release location')
    files = manifest['files']
    if 'coord.py' not in files or set(files)!={f.name for f in directory.iterdir()}:
        raise ValueError('incomplete release or unexpected files')
    for name, digest in files.items():
        source = directory/name
        if (source.is_symlink() or not source.is_file() or
                sha256(source.read_bytes()).hexdigest()!=digest):
            raise ValueError('installed release differs at '+name)
    return directory,manifest


if __name__=='__main__':
    home = Path(__file__).resolve().parent
    try:
        code,active = select(home)
        if active.get('repo'):
            os.environ['GH_REPO'] = active['repo']
        os.environ['COORD_HOME'] = str(home)
    except (KeyError,OSError,TypeError,ValueError) as exc:
        msg = 'check installed ledger release, '+' '.join(str(exc).splitlines())
        print(json.dumps({'refused':msg}) if '--json' in sys.argv else 'refused '+msg,file=sys.stderr)
        sys.exit(2)
    runpy.run_path(str(code/'coord.py'),run_name='__main__')
