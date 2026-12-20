"""Owner-local ChessSI coordination. Immutable records, no lock across WSL and Windows."""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
AZ = timezone(timedelta(hours=-7))
KINDS = ('match', 'gauntlet', 'train', 'datagen', 'build', 'probe', 'analysis')
MODES = ('normal', 'peak', 'gaming-hold')


class Refused(ValueError):
    """A rule violation or unavailable evidence. The CLI renders just one line."""


def require(ok, message):
    if not ok:
        raise Refused(message)


def agent_name(name):
    require(name and re.fullmatch('[a-z][a-z0-9_-]{0,47}', name), 'choose --agent or COORD_AGENT')
    return name


def timestamp():
    return datetime.now(timezone.utc)


def iso(text):
    when = datetime.fromisoformat(text.replace('Z', '+00:00'))
    require(when.utcoffset() is not None, 'an ISO timestamp needs a UTC offset')
    return when


def peak(now):
    local = now.astimezone(AZ)
    return local.weekday() < 5 and 16 <= local.hour < 19


def wire(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def load(path):
    with path.open(encoding='utf-8-sig') as f:
        return json.load(f)


def local_path(value):
    """Understand either native spelling of a shared drive. No shell expansion."""
    s = str(value)
    if os.name == 'nt':
        match = re.fullmatch(r'/mnt/([a-zA-Z])(?:/(.*))?', s)
        if match:
            return Path(match[1] + ':/' + (match[2] or ''))
        if s.startswith('/'):
            return Path(r'\\wsl.localhost\Ubuntu' + s.replace('/', '\\'))
    elif re.match(r'^[A-Za-z]:[/\\]', s):
        return Path('/mnt', s[0].lower(), s[3:].replace('\\', '/'))
    return Path(s).expanduser()


def wsl_path(path):
    s = str(path)
    if os.name == 'nt':
        s = Path(path).absolute().as_posix()
        if s.lower().startswith(('//wsl.localhost/ubuntu/', '//wsl$/ubuntu/')):
            return '/' + s.split('/', 4)[4]
        require(re.match('^[A-Za-z]:/', s), 'use a local drive or WSL Ubuntu path')
        return '/mnt/' + s[0].lower() + s[2:]
    return str(Path(path).absolute())


def home(value=None):
    chosen = value or os.getenv('COORD_HOME')
    if chosen:
        return local_path(chosen).resolve()
    if os.name == 'nt':
        return Path.home() / 'chesssi-coord'
    parts = HERE.parts
    if len(parts) > 5 and parts[1:3] == ('mnt', 'c') and parts[3].lower() == 'users':
        return Path(*parts[:5]) / 'chesssi-coord'
    if 'WSL_DISTRO_NAME' in os.environ:
        raise Refused('set COORD_HOME to the neutral folder on the shared drive')
    return Path.home() / 'chesssi-coord'


def install(path, data):
    """Publish fully flushed bytes under one never-overwritten name on NTFS.

    Atomic create-if-absent matters. Plain POSIX rename can replace a winner.
    An interrupted writer may leave an invisible .tmp, never a partial record.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.' + uuid4().hex + '.tmp')
    with tmp.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        try:
            os.link(tmp, path)
        except FileExistsError:
            return False
        except PermissionError:
            # Some DrvFS versions report EACCES on a lost publication race.
            if path.is_file():
                return False
            raise
        return True
    finally:
        # An antivirus or native reader may briefly hold the losing temp handle.
        # Publication is already decided. A stale temp has no ledger semantics.
        try:
            tmp.unlink(missing_ok=True)
        except PermissionError:
            pass


def config(root):
    path = root / 'config.json'
    cfg = load(path if path.is_file() else HERE / 'config.json')
    require(type(cfg['cores']) is int and 1 <= cfg['cores'] <= 4096, 'config cores')
    require(math.isfinite(cfg['max_busy']) and 0 < cfg['max_busy'] <= cfg['cores']
            and cfg['evidence'], 'config max_busy requires measured evidence')
    require(type(cfg['gaming_gpu']) is int and str(cfg['gaming_gpu']) in cfg['gpus'], 'config gaming_gpu')
    if cfg.get('feeder_share') is not None:
        spec = cfg['feeder_share']
        require(type(spec['core']) is int and 0<=spec['core']<cfg['cores'] and
                type(spec['gpu']) is int and str(spec['gpu']) in cfg['gpus'] and
                0<spec['analysis_max']<=.15, 'config feeder_share')
    for key in MODES:
        require(set(cfg['modes'][key]) <= set(KINDS), 'invalid config mode ' + key)
    require(0 < cfg['hook_timeout'] <= 120, 'config hook_timeout')
    return cfg


class Ledger:
    """Order dependent decisions by publication, never by two machines' clocks."""

    def __init__(self, root, who, session):
        self.root = root
        self.agent = who
        self.session = session
        self.folder = root / 'records'
        self.events = []
        self.cfg = config(root)

    def init(self):
        install(self.root / 'config.json', (HERE / 'config.json').read_bytes())
        self.cfg = config(self.root)
        for agent in ('astra', 'claude'):
            (self.root / 'hooks' / agent).mkdir(parents=True, exist_ok=True)
        self.folder.mkdir(parents=True, exist_ok=True)

    def path(self, seq):
        return self.folder / f'{seq:012d}.json'

    def read(self):
        # A contiguous prefix is a snapshot, even if a writer is active.
        # Readers poll only the next file after the initial fold.
        if not self.events and self.folder.exists():
            seqs = [int(p.stem) for p in self.folder.glob('*.json')
                    if re.fullmatch('[0-9]{12}', p.stem)]
            if seqs:
                require(max(seqs) <= 100000000, 'record sequence out of range')
                require(self.path(1).is_file(), 'missing first record')
                end = max(seqs)
            else:
                end = 0
        else:
            end = len(self.events)
        while True:
            number = len(self.events) + 1
            try:
                row = load(self.path(number))
            except FileNotFoundError:
                require(number > end, f'missing record {number}')
                break
            require(row['seq'] == number and re.fullmatch(f'{number:012d}-[0-9a-f]{{12}}', row['id'])
                    and row['type'] and row['session'], f'invalid record {number}')
            agent_name(row['agent'])
            iso(row['ts'])
            self.events.append(row)
        return self.events

    def commit(self, decide):
        """On conflict refold and validate the *whole decision* before retrying.

        Returning an existing record makes a retry a read (e.g. a live key).
        No hook or other side effect belongs inside decide().
        """
        agent_name(self.agent)
        require(self.session and len(self.session) <= 256, 'provide a session name')
        if not (self.root / 'config.json').is_file():
            self.init()
        # A long-running watcher must honor updates to the local evidence file.
        self.cfg = config(self.root)
        for _ in range(256):
            rows = self.read()
            fields = decide(rows)
            if fields is None or 'id' in fields:
                return fields
            require(fields.get('type') and not {'seq','ts','agent','session'} & fields.keys(),
                    'missing type or reserved fields')
            seq = len(rows) + 1
            record = dict(id=f'{seq:012d}-' + uuid4().hex[:12], seq=seq,
                          ts=timestamp().isoformat(), agent=self.agent, session=self.session, **fields)
            body = (wire(record) + '\n').encode('utf-8')
            require(len(body) <= 256*1024, 'record larger than 256 KiB')
            if install(self.path(seq), body):
                self.events.append(record)
                return record
            time.sleep(.001)
        raise Refused('busy ledger, retry after current writers finish')


def find(rows, key, kind=None):
    for row in reversed(rows):
        if row['id'] == key and (not kind or row['type'] == kind):
            return row
    raise Refused(f'unknown {kind or "record"} {key}')


def items(rows, kind):
    return [r for r in rows if r['type'] == kind]


def latest(rows, kind, by):
    return {r[by]:r for r in items(rows,kind)}


def cores(text, size):
    found = set()
    for part in text.split(','):
        m = re.fullmatch(r'(\d+)(?:-(\d+))?',part)
        require(m, 'use a core list like 0-13,17')
        lo, hi = int(m[1]), int(m[2] or m[1])
        require(0 <= lo <= hi < size, f'core outside 0-{size - 1}')
        found.update(range(lo,hi+1))
    return sorted(found)
