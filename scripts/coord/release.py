"""Stage reviewed Git objects separately from explicit, idle-only activation."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from ledger import Ledger, home, install, items, require, wire
from resources import state


def bundle(commit):
    # Git applies the current subdirectory as a second filter even
    # for a subtree revision. Always archive from the checkout root.
    repo = HERE.parents[1]
    require(re.fullmatch('[a-f0-9]{40}',commit),'give the full reviewed commit')
    data = subprocess.check_output(['git','--no-replace-objects','archive','--format=tar',
                                    commit+':scripts/coord'],cwd=repo,timeout=30)
    files = {}
    with tarfile.open(fileobj=BytesIO(data),mode='r:') as archive:
        for item in archive:
            require(item.isfile() and item.size<=1024*1024 and
                    re.fullmatch('[A-Za-z0-9_-]+(?:[.][A-Za-z0-9]+)?',item.name) and
                    item.name not in files,'unexpected archived file '+item.name)
            with archive.extractfile(item) as f:
                files[item.name] = f.read()
    require({'coord','coord.cmd','coord.py','bootstrap.py','ledger.py','release.py','config.json'}<=files.keys(),
            'incomplete release tree')
    require(b'\r' not in files['coord'],'bash launcher requires LF')
    return files


def inspect(path, files):
    require(path.resolve()==path and set(files)=={p.name for p in path.iterdir()},
            'unexpected release location or contents')
    for name,data in files.items():
        p = path/name
        require(not p.is_symlink() and p.is_file() and p.read_bytes()==data,'release differs at '+name)


def stage(root, commit, files):
    destination = root/'releases'/commit
    require(root.resolve()==root and not (root/'releases').is_symlink(),'require a local release directory')
    destination.parent.mkdir(exist_ok=True)
    if not destination.exists():
        with TemporaryDirectory(dir=destination.parent,prefix='.stage-') as name:
            scratch = Path(name)/'payload'
            for file,data in files.items():
                require(install(scratch/file,data),'unexpected staging conflict')
            (scratch/'coord').chmod(0o755)
            inspect(scratch,files)
            scratch.rename(destination)
    inspect(destination,files)
    return destination


def digest(files):
    return {name:sha256(data).hexdigest() for name,data in sorted(files.items())}


def write(path, data):
    tmp = path.with_name('.'+uuid4().hex+'.tmp')
    with tmp.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if path.name=='coord':
        tmp.chmod(0o755)
    os.replace(tmp,path)


def activate(db, commit, files, previous, repo):
    root = db.root
    inspect(root/'releases'/commit,files)
    require(re.fullmatch('[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo),'specify the GitHub repository slug')
    entry = {'coord.py':files['bootstrap.py'],'coord':files['coord'],'coord.cmd':files['coord.cmd']}
    manifest = dict(release=commit,files=digest(files),entries=digest(entry),repo=repo)
    pointer = root/'active.json'
    db.read()

    def prepare(rows):
        last = next(iter(reversed(items(rows,'install'))),None)
        require(not db.config_status()['config_pending'],'configuration change pending')
        pending = db.pending_install()
        if pending:
            require(all(pending[k]==v for k,v in manifest.items()) and
                    pending['previous']==previous and pending['agent']==db.agent and
                    pending['session']==db.session,'another activation is pending '+pending['id'])
        prior = last['release'] if last else 'none'
        require(prior==previous,'installed version changed, review status')
        head = state(db,rows)
        require(head['mode']=='normal' and not head['loans'] and not head['live'] and not head['monitor'],
                'need normal mode, no live claims, loans or monitor')
        # A current launcher is either the known predecessor or a byte
        # identical copy already installed during an interrupted upgrade.
        for name,data in entry.items():
            path = root/name
            require(not path.is_symlink(),'symlink entry point '+name)
            if path.exists():
                value = path.read_bytes()
                require(value==data or (last and sha256(value).hexdigest()==last['entries'].get(name)),
                        'unrecognized launcher '+name)
        require(not pointer.is_symlink(),'symlink release pointer')
        if pointer.exists():
            active = json.loads(pointer.read_bytes())
            require(active==manifest or (last and all(active[k]==last[k] for k in manifest)),
                    'release pointer differs from the expected install')
        return pending or dict(type='install-prepared',previous=prior,**manifest)
    staged = db.commit(prepare)
    # One switch for both platforms on all later upgrades. Bootstrap
    # migration is explicit and accepts only the recorded predecessor.
    write(pointer,(wire(manifest)+'\n').encode())
    for name,data in entry.items():
        path = root/name
        if path.is_file() and path.read_bytes()==data:
            continue
        if path.is_file():
            backup = root/('before-'+staged['id']+'-'+name)
            require(install(backup,path.read_bytes()) or backup.read_bytes()==path.read_bytes(),
                    'launcher backup differs')
        write(path,data)
    inspect(root/'releases'/commit,files)
    require(json.loads(pointer.read_bytes())==manifest and
            all((root/name).read_bytes()==data for name,data in entry.items()),'activation mismatch')
    def finish(rows):
        prior = next((r for r in reversed(items(rows,'install')) if r.get('prepared')==staged['id']),None)
        if prior:
            return prior
        require(db.pending_install()==staged,'activation changed during verification')
        return dict(type='install',previous=previous,prepared=staged['id'],
                    config_sha256=db.settings['config_sha256'],**manifest)
    return db.commit(finish)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home',required=True)
    cmd = parser.add_subparsers(dest='action',required=True)
    cmd.add_parser('stage').add_argument('commit')
    publish = cmd.add_parser('activate')
    publish.add_argument('commit')
    for arg in ('--previous','--repo','--agent','--session'):
        publish.add_argument(arg,required=True)
    args = parser.parse_args()
    root = home(args.home)
    files = bundle(args.commit)
    require((root/'instance.json').is_file(),'initialize the exact private home first')
    if args.action=='stage':
        print(stage(root,args.commit,files))
    else:
        db = Ledger(root,args.agent,args.session)
        receipt = activate(db,args.commit,files,args.previous,args.repo)
        print(receipt['release'],receipt['id'])


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,tarfile.TarError) as exc:
        sys.exit('refused '+' '.join(str(exc).splitlines()))
