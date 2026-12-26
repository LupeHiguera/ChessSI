"""Small WSL probes. One bounded invocation from Windows, no shell interpolation."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from tempfile import TemporaryFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger import Refused, require, wire, wsl_path


def ubuntu(args):
    return (['wsl.exe', '-d', 'Ubuntu', '--exec'] if os.name == 'nt' else []) + args


def counters(path=Path('/proc/stat')):
    values = {}
    for line in path.read_text().splitlines():
        parts = line.split()
        if not parts or not re.fullmatch(r'cpu\d+', parts[0]):
            continue
        # Guest and guest_nice are already included in user and nice.
        v = list(map(int,parts[1:9]))
        require(len(v) == 8, 'invalid WSL CPU counters')
        values[int(parts[0][3:])] = (sum(v),v[3]+v[4])
    return values


def busy(first, second, count):
    result = {}
    for i in range(count):
        require(i in first and i in second, f'WSL cpu{i} missing, check config')
        total = second[i][0] - first[i][0]
        idle = second[i][1] - first[i][1]
        require(total > 0, f'WSL cpu{i} sample unavailable')
        result[str(i)] = max(0., min(1., 1. - idle/total))
    return result


def sessions():
    p = subprocess.run(['tmux','list-sessions','-F',
                        '#{session_name} #{session_id} #{session_created} #{pid}'],
                       capture_output=True, text=True, timeout=4)
    if p.returncode:
        require('no server running' in p.stderr or 'No such file' in p.stderr or
                'no sessions' in p.stderr, 'cannot inspect tmux: ' + p.stderr.strip())
        return {}
    return dict(line.split(' ',1) for line in p.stdout.splitlines())


def probe(proofs, size, measure):
    if measure:
        first = counters()
        time.sleep(2)
        usage = busy(first,counters(),size)
    else:
        usage = {}
    tmux = sessions() if any('tmux' in t for t in proofs) else {}
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    tokens = {}
    for proof in proofs:
        if 'tmux' in proof:
            name = proof['tmux']
            require(re.fullmatch('[A-Za-z0-9_-]+',name), 'provide one exact tmux session')
            token = tmux.get(name)
        else:
            pid = proof['pid']
            require(isinstance(pid,int) and pid > 0, 'positive WSL PID required')
            try:
                fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
                token = fields[19] if fields[0] not in ('Z','X') else None
            except (FileNotFoundError, ProcessLookupError):
                token = None
        tokens[wire(proof)] = boot + '/' + token if token else None
    return {'tokens':tokens, 'usage':usage}


def observe(proofs, size, measure=False):
    if os.name != 'nt':
        return probe(proofs,size,measure)
    # A single RPC also keeps PID and tmux evidence on the same OS.
    cmd = ubuntu(['python3','-I','-B',wsl_path(__file__)])
    p = subprocess.run(cmd, input=wire([proofs,size,measure]).encode(),
                       capture_output=True, timeout=25)
    require(p.returncode == 0, 'Ubuntu probe failed: ' + p.stderr.decode(errors='replace')[:300])
    return json.loads(p.stdout)


def script_bytes(root, agent, supplied, fingerprint=None):
    base = root / 'hooks' / agent
    from ledger import local_path
    path = local_path(supplied)
    path = path if path.is_absolute() else base / path
    # Only an agent's private, previously installed job scripts can be called.
    require(base.resolve() == base and path.resolve().parent == base and not path.is_symlink()
            and path.suffix == '.sh' and path.is_file(), f'hook must be a local .sh in {base}')
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    require(b'\r' not in data and b'\0' not in data and len(data) <= 256*1024, 'invalid hook, use LF')
    require(fingerprint is None or digest == fingerprint, 'registered hook changed')
    return path.name, digest, data


def script(root, agent, supplied):
    name, digest, _ = script_bytes(root,agent,supplied)
    return name, digest


def hook(ledger, claim, event, action):
    agent = claim['agent']
    hashes = claim.get('hook_hashes')
    require(isinstance(hashes,dict) and hashes.get(action),'missing registered hook fingerprint')
    name, _, data = script_bytes(ledger.root,agent,claim['hooks'][action],hashes[action])
    file = ledger.root / 'hooks' / agent / name
    # No event text, user messages, or log data are used as code.
    seconds = ledger.cfg['hook_timeout']
    # The primary timer runs inside Ubuntu and covers the hook's process
    # group even when the caller is wsl.exe. The outer timer bounds a hung
    # transport. Hooks must run in the foreground and be idempotent.
    cmd = ubuntu(['env', '-u', 'BASH_ENV', '-u', 'ENV', 'COORD_HOME=' + wsl_path(ledger.root), 'COORD_CLAIM=' + claim['id'],
                  'COORD_EVENT=' + event['id'], 'COORD_ACTION=' + action,
                  'COORD_SCRIPT=' + wsl_path(file), 'COORD_AGENT=' + agent,
                  'timeout','--signal=TERM','--kill-after=2s',str(seconds)+'s',
                  'bash', '--noprofile', '--norc', '-s', '--'])
    # Execute the exact bytes checked above. A file replacement cannot substitute a new script.
    with TemporaryFile() as result_log:
        result = subprocess.run(cmd, input=data, stdout=result_log,
                                stderr=subprocess.STDOUT, timeout=seconds+10)
        result_log.seek(0)
        note = ' '.join(result_log.read(640).decode('utf-8',errors='replace').splitlines())
    require(result.returncode == 0, f'{action} hook exit {result.returncode} {note}')
    return note


if __name__ == '__main__':
    try:
        print(wire(probe(*json.load(sys.stdin))))
    except (Refused, OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
