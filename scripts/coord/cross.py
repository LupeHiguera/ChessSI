"""Opt-in C/J on Ubuntu only. Never synthesize Windows writers on Linux."""
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parent))
import inbox
from ledger import (HERE, Ledger, Refused, iso, local_path, peak, require, timestamp)


def check(end, reserve=0):
    require(not peak(timestamp()),'load checks are forbidden at peak')
    require(end - time.time() > reserve, 'insufficient time left for load checks')
    for file in Path('/proc').glob('[0-9]*/comm'):
        try:
            require(not file.read_text().strip().lower().startswith('fastchess'),
                    'C and J require no live match')
        except (FileNotFoundError,ProcessLookupError):
            pass


def busy_loop(core, end):
    os.sched_setaffinity(0,{core})
    finish = min(time.time()+12,end-2)
    while time.time() < finish:
        check(end)
        until = min(finish,time.time()+.20)
        while time.time()<until:
            pass


def test_load(case, core, end):
    check(end,20)
    require(core in os.sched_getaffinity(0),'select a spare core within the allowed set')
    before = case.run(case.a,'status')
    require(core not in before['busy_cores'],'requested load core is already busy')
    check(end,15)
    cmd = [sys.executable,'-I','-B',__file__,'busy',str(core),str(end)]
    with subprocess.Popen(cmd) as p:
        try:
            time.sleep(.2)
            q = case.run(case.a,'preflight','--kind','analysis','--cores',str(core))
            require(core in q['busy_cores'] and q['measured']==q['in_use'],'preflight missed busy core')
            check(end,8)
            s = case.run(case.a,'status')
            require(p.poll() is None and core in s['undeclared_cores'], 'status missed undeclared load')
        finally:
            # Only the short, unclaimed dummy above.
            if p.poll() is None:
                p.terminate()
    return f'PASS, preflight and status detected CPU {core}'


def win(path):
    return subprocess.check_output(['wslpath','-w',str(path)],text=True).strip()


def windows():
    override = os.getenv('COORD_WINDOWS_PYTHON')
    if override:
        path = local_path(override)
        require(path.is_file() and path.suffix.lower()=='.exe','COORD_WINDOWS_PYTHON must be a native executable')
        return str(path)
    parts = HERE.parts
    if len(parts)>5 and parts[1:3]==('mnt','c') and parts[3].lower()=='users':
        base = Path(*parts[:5])/'AppData/Local/Programs/Python'
        for p in sorted(base.glob('Python3*/python.exe'),reverse=True):
            if re.fullmatch(r'Python3[1-9]\d',p.parent.name):
                return str(p)
    raise Refused('J requires COORD_WINDOWS_PYTHON pointing to Windows Python 3.10+')


def native_cores(spec, allowed):
    if not spec:
        return [None, None]
    require(re.fullmatch(r'[0-9]+,[0-9]+',spec),'give two Windows writer cores')
    cores = list(map(int,spec.split(',')))
    require(len(set(cores))==2 and all(c in allowed and c<64 for c in cores),
            'choose two distinct cores inside the reservation')
    return cores


def pin_native(core):
    # Restrict this disposable writer only. One processor group is supported.
    import ctypes
    from ctypes import wintypes
    mask = ctypes.c_size_t
    require(os.name=='nt' and 0<=core<8*ctypes.sizeof(mask),'invalid native CPU')
    kernel = ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetProcessAffinityMask.argtypes = [wintypes.HANDLE,mask]
    kernel.GetProcessAffinityMask.argtypes = [wintypes.HANDLE,ctypes.POINTER(mask),ctypes.POINTER(mask)]
    me = kernel.GetCurrentProcess()
    eligible, system = mask(),mask()
    def read():
        require(kernel.GetProcessAffinityMask(me,ctypes.byref(eligible),ctypes.byref(system)),
                'cannot read own Windows affinity')
        return eligible.value
    bit = 1<<core
    require(read() & bit,'Windows writer CPU unavailable')
    require(kernel.SetProcessAffinityMask(me,bit) and read()==bit,'cannot pin Windows writer')


def writer(root, who, end, core=None):
    require(root.name.startswith('chesssi-coord-') and (root/'fixture').is_file(),
            'writer expects a temporary test ledger')
    require((os.name=='nt')==who.startswith('windows'),'wrong writer platform')
    if core is not None:
        pin_native(core)
    ledger = Ledger(root,who,who)
    body = root/'body.txt'
    options = SimpleNamespace(to='reader',body_file=body,relay=False,verbatim_file=None,
                              heard_at=None,heard_by=None,re=None,thread='test',needs_reply=False)
    def barrier(label):
        (root/(who+'.'+label)).touch(exist_ok=False)
        while not (root/label).exists():
            require(time.time()+3<end and not (root/'abort').exists(),'writer barrier timed out')
            time.sleep(.025)
    barrier('start')
    for n in range(500):
        if n==25:
            barrier('resume')
        if n%8==0:
            require(time.time()+3<end and not (root/'abort').exists(),'writer interrupted')
        options.thread = str(n)
        inbox.send(ledger,options)
    print(os.name,who,500,flush=True)


def stress(case,end):
    check(end,75)
    cores = native_cores(os.getenv('COORD_WINDOWS_CORES'),os.sched_getaffinity(0))
    exe = windows()
    root = case.path
    require(str(root).startswith('/mnt/'), 'J requires a checkout on a shared drive')
    (root/'fixture').touch(exist_ok=False)
    workers = {}
    samples = []
    def inspect():
        check(end,5)
        for name,p in workers.items():
            if p.poll() not in (None,0):
                raise Refused(name+' failed: '+p.stderr.read().strip()[-650:])
    def barrier(label):
        while not all((root/(name+'.'+label)).exists() for name in workers):
            inspect()
            time.sleep(.09)
        (root/label).touch(exist_ok=False)
    def sample():
        inspect()
        status = case.run(case.a,'status')
        samples.append(status['records'])
    try:
        for i in range(4):
            name = ('windows' if i<2 else 'ubuntu') + str(i%2)
            args = ([exe,'-I','-B',win(__file__),'write',win(root)] if i<2 else
                    [sys.executable,'-I','-B',__file__,'write',str(root)])
            args.extend([name,str(end)])
            if i<2 and cores[i] is not None:
                args.append(str(cores[i]))
            workers[name] = subprocess.Popen(args,text=True,
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        barrier('start')
        sample()
        barrier('resume')
        while any(p.poll() is None for p in workers.values()):
            sample()
        inspect()
        for name,p in workers.items():
            out,err = p.communicate(timeout=4)
            platform = 'nt' if name.startswith('windows') else 'posix'
            require(out.strip()==f'{platform} {name} 500', 'unexpected writer output '+out[:90])
        sample()
        # Read every published file independently of both writers and
        # snapshots. A valid cache alone cannot prove source parseability.
        data = Ledger(root,'reader','audit').read(use_cache=False)
        require(data==case.root.read(),'cached view diverged from source records')
        require(samples==sorted(samples) and samples[0]<2000 and samples[-1]==len(data)==2000,
                'inconsistent cross-system snapshots')
        actual = {(r['agent'],int(r['thread'])) for r in data}
        require(len({r['id'] for r in data})==2000 and
                actual=={(who,i) for who in workers for i in range(500)},'missing or duplicate entry')
        body = case.b.read_bytes()
        require(all(r['type']=='msg' and r['body'].encode()==body for r in data),
                'body mismatch')
        return f'PASS, 2 Windows and 2 Ubuntu, 2,000 records, status counts {samples}'
    finally:
        (root/'abort').touch()
        for p in workers.values():
            try:
                p.wait(timeout=6)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait(timeout=5)
            p.stdout.close()
            p.stderr.close()


def run(letter,case,args):
    require(args.load and sys.platform=='linux','explicit WSL --load only')
    require(args.deadline,'give a deadline inside the reserved idle interval')
    end = min(time.time()+240,iso(args.deadline).timestamp())
    if letter=='C':
        return test_load(case,args.load_core,end)
    return stress(case,end)


if __name__=='__main__':
    if sys.argv[1]=='write':
        writer(Path(sys.argv[2]),sys.argv[3],float(sys.argv[4]),
               int(sys.argv[5]) if len(sys.argv)==6 else None)
    elif sys.argv[1]=='busy':
        busy_loop(int(sys.argv[2]),float(sys.argv[3]))
