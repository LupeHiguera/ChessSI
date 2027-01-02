"""Owner-local ChessSI coordination. Immutable records, no lock across WSL and Windows."""
import hashlib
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


def validate(cfg):
    require(type(cfg['cores']) is int and 1 <= cfg['cores'] <= 4096, 'config cores')
    require(math.isfinite(cfg['max_busy']) and 0 < cfg['max_busy'] <= cfg['cores']
            and cfg['evidence'], 'config max_busy requires measured evidence')
    if cfg['max_busy']>16:
        require(cfg['max_busy']<=16.5 and cfg.get('trial',{}).get('after'),
                'trial requires a dated ledger reference and max_busy <= 16.5')
    require(type(cfg['gaming_gpu']) is int and str(cfg['gaming_gpu']) in cfg['gpus'], 'config gaming_gpu')
    if cfg.get('feeder_share') is not None:
        spec = cfg['feeder_share']
        require(type(spec['core']) is int and 0<=spec['core']<cfg['cores'] and
                type(spec['gpu']) is int and str(spec['gpu']) in cfg['gpus'] and
                0<spec['analysis_max']<=.15, 'config feeder_share')
    for key in MODES:
        require(set(cfg['modes'][key]) <= set(KINDS), 'invalid config mode ' + key)
    require(type(cfg['hook_timeout']) is int and 0 < cfg['hook_timeout'] <= 120, 'config hook_timeout')
    return cfg


def proposed(root):
    blob = (root/'config.json').read_bytes()
    require(len(blob)<=65536,'config too large')
    cfg = validate(json.loads(blob.decode('utf-8-sig')))
    return dict(config_sha256=hashlib.sha256(blob).hexdigest(),config=cfg)


def valid_row(row, number):
    require(row['seq'] == number and re.fullmatch(f'{number:012d}-[0-9a-f]{{12}}', row['id'])
            and row['type'] and row['session'], f'invalid record {number}')
    agent_name(row['agent'])
    iso(row['ts'])
    return row


CHUNK = 128


def block_digest(rows):
    # The immutable last record attests to this exact block. Its digest
    # omits only the attestation itself. No extra publication slot needed.
    last = dict(rows[-1])
    last.pop('block_sha256',None)
    return hashlib.sha256(wire([*rows[:-1],last]).encode()).hexdigest()


class Ledger:
    """Order dependent decisions by publication, never by two machines' clocks."""

    def __init__(self, root, who, session):
        self.root = root
        self.agent = who
        self.session = session
        self.folder = root / 'records'
        self.events = []
        self.marker = root/'instance.json'
        self.identity = None
        self.settings = None
        self.cfg = None
        if self.marker.is_file():
            self.identify()

    def init(self):
        install(self.root / 'config.json', (HERE / 'config.json').read_bytes())
        for agent in ('astra', 'claude'):
            (self.root / 'hooks' / agent).mkdir(parents=True, exist_ok=True)
        self.folder.mkdir(parents=True, exist_ok=True)
        if not self.marker.is_file():
            marker = dict(schema=1,ledger=uuid4().hex,ts=timestamp().isoformat(),**proposed(self.root))
            install(self.marker,(wire(marker)+'\n').encode())
        self.identify()
        self.read()

    def identify(self):
        require(self.marker.is_file() and self.folder.is_dir(),
                f'uninitialized ledger {self.root}, check COORD_HOME and run init explicitly')
        data = load(self.marker)
        require(data['schema']==1 and re.fullmatch('[a-f0-9]{32}',data['ledger']),'invalid ledger marker')
        if self.identity:
            require(self.identity==data['ledger'],'ledger changed under reader')
            return
        self.identity = data['ledger']
        self.settings = data
        self.cfg = validate(data['config'])

    def config_status(self):
        # The file proposes new settings. The last recorded version stays
        # effective until an explicit config-record names the exact bytes.
        try:
            raw = (self.root/'config.json').read_bytes()
            disk = hashlib.sha256(raw).hexdigest()
        except OSError:
            disk = None
        digest = self.settings['config_sha256']
        return dict(config_sha256=digest,file_sha256=disk,config_pending=disk!=digest,
                    config_record=self.settings.get('id','init'),instance=self.identity)

    def pending_install(self):
        last = next((r for r in reversed(self.events) if r['type'] in ('install','install-prepared')),None)
        return last if last and last['type']=='install-prepared' else None

    def ready(self):
        require(not self.pending_install(),'release activation pending, inspect status')
        require(not self.config_status()['config_pending'],
                'config changed or missing, review status and config-record before admission')

    def record_config(self, expected, reason):
        def change(rows):
            require(not self.pending_install(),'release activation pending')
            new = proposed(self.root)
            require(reason.strip() and expected==new['config_sha256'],'supply reviewed file SHA-256 and reason')
            if new['config']['max_busy']>16:
                find(rows,new['config']['trial']['after'])
            if self.settings['config_sha256']==expected:
                return None
            return dict(type='config',previous=self.settings['config_sha256'],reason=reason,**new)
        return self.commit(change) or self.config_status()

    def path(self, seq):
        return self.folder / f'{seq:012d}.json'

    def extend(self,row):
        if row['type']=='config':
            require(row['previous']==self.settings['config_sha256'],'config history mismatch')
            self.settings = row
            self.cfg = validate(row['config'])
        self.events.append(row)

    def cache(self, end):
        return self.root/'cache'/self.identity/f'{end:012d}.pack'

    def pack(self, end, repair=False):
        # A failed cache write must never turn an actual commit into a retry.
        try:
            data = wire(self.events[end-CHUNK:end]).encode()
            body = hashlib.sha256(data).hexdigest().encode()+b'\n'+data
            path = self.cache(end)
            if not install(path,body) and repair and path.read_bytes()!=body:
                tmp = path.with_name(uuid4().hex+'.tmp')
                with tmp.open('xb') as f:
                    f.write(body)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp,path)
            return True
        except (ValueError, OSError, MemoryError):
            return False

    def unpack(self, start):
        # Immutable source records remain authoritative. Never trust an
        # incomplete or malformed pack, or one belonging to a different home.
        try:
            path = self.cache(start+CHUNK)
            if path.stat().st_size>CHUNK*256*1024+100:
                return None
            header, _, data = path.read_bytes().partition(b'\n')
            if header!=hashlib.sha256(data).hexdigest().encode():
                return None
            rows = json.loads(data)
            if type(rows) is list and len(rows)==CHUNK:
                checked = [valid_row(x,n) for n,x in enumerate(rows,start+1)]
                anchor = load(self.path(start+CHUNK))
                if anchor!=checked[-1]:
                    return None
                if 'block_sha256' in anchor:
                    if block_digest(checked)!=anchor['block_sha256']:
                        return None
                else:
                    # Older writers did not bind their block. Read
                    # those bounded legacy records, never trust a self-hash.
                    if any(load(self.path(i))!=r for i,r in enumerate(checked[:-1],start+1)):
                        return None
                return checked
        except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError,RecursionError):
            pass
        return None

    def rebuild(self):
        require(not self.events,'rebuild needs a fresh reader')
        rows = self.read(use_cache=False)
        for end in range(CHUNK,len(rows)+1,CHUNK):
            require(self.pack(end,True),f'cannot write pack {end}')
            require(self.unpack(end-CHUNK)==rows[end-CHUNK:end],f'cannot verify pack {end}')
        return dict(records=len(rows),verified_packs=len(rows)//CHUNK)

    def read(self, use_cache=True):
        if not self.identity:
            self.identify()
        else:
            require(self.marker.is_file(),'ledger marker disappeared')
        # One directory listing on cold start. A missing source record
        # fails closed even when a cached block still contains that row.
        end = len(self.events)
        if not end:
            seqs = {int(p.stem) for p in self.folder.glob('*.json') if re.fullmatch('[0-9]{12}',p.stem)}
            end = max(seqs,default=0)
            require(0 not in seqs and end<=100_000_000,'record sequence out of range')
            # Directory iteration need not be a snapshot across two kernels.
            # Recheck any apparent hole before concluding a record is lost.
            if len(seqs)!=end:
                for number in range(1,end+1):
                    if number not in seqs:
                        require(self.path(number).is_file(),f'missing record {number}')
        while True:
            start = len(self.events)
            if use_cache and start%CHUNK==0 and start+CHUNK<=end:
                group = self.unpack(start)
                if group:
                    for row in group:
                        self.extend(row)
                    continue
            number = start+1
            try:
                row = load(self.path(number))
            except FileNotFoundError:
                require(number>end,f'missing record {number}')
                break
            self.extend(valid_row(row,number))
        return self.events


    def commit(self, decide):
        """On conflict refold and validate the *whole decision* before retrying.

        Returning an existing record makes a retry a read (e.g. a live key).
        No hook or other side effect belongs inside decide().
        """
        agent_name(self.agent)
        require(self.session and len(self.session) <= 256, 'provide a session name')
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
            if seq%CHUNK==0:
                record['block_sha256'] = block_digest([*rows[seq-CHUNK:],record])
            body = (wire(record) + '\n').encode('utf-8')
            require(len(body) <= 256*1024, 'record larger than 256 KiB')
            if install(self.path(seq), body):
                self.extend(record)
                if seq % CHUNK==0:
                    self.pack(seq)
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
