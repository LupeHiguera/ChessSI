"""Bounded fastchess evidence used by both the observer and test completion."""
from collections import deque
from hashlib import sha256
import os
import re

from ledger import Refused, local_path, require

MAX_LOG = 64*1024*1024
MAX_LINE = 65536
FLAG = re.compile(rb'loses on time|time forfeit',re.I)


def previous(rows, ref):
    return next((r['log_state'] for r in reversed(rows)
                 if r['type']=='load' and r['test']==ref and r.get('log_state')),None)


def inspect(path, prior=None):
    """Read a stable byte prefix. Only complete lines count. Verify the
    previous prefix, even if a replacement has already grown past its size."""
    flags = games = length = 0
    terminal = interrupted = after_terminal = False
    history = deque(maxlen=24)
    caps = set()
    h = sha256()
    known = prior['bytes'] if prior else 0
    with local_path(path).open('rb') as f:
        size = os.fstat(f.fileno()).st_size
        require(size<=MAX_LOG,'match log larger than 64 MiB')
        require(size>=known,'match log truncated')
        while length<size:
            line = f.readline(min(MAX_LINE+1,size-length))
            require(line and len(line)<=MAX_LINE,'oversized line or concurrent truncation')
            if not line.endswith(b'\n'):
                break
            h.update(line)
            if length<known<=length+len(line):
                require(length+len(line)==known and h.hexdigest()==prior['sha256'],
                        'match log prefix changed')
            length += len(line)
            history.append(line.strip().decode('utf-8',errors='replace'))
            # Fastchess emits "Finished match" on an interrupted session
            # as well. An appended restart must not inherit that end.
            new_session = line.startswith((b'Loading config file',b'Started game '))
            if terminal and (new_session or line.startswith((b'Finished game ',b'Results of '))):
                after_terminal = True
            if new_session:
                interrupted = False
            if line.startswith(b'Tournament was interrupted'):
                interrupted = True
            if history[-1]=='Finished match' and not interrupted:
                terminal = True
            if line.startswith(b'Started game '):
                m = re.search(rb' of (\d+) ',line)
                if m:
                    caps.add(int(m[1]))
            games += line.startswith(b'Finished game ')
            flags += bool(FLAG.search(line))
    require(length>=known,'match log lost complete lines')
    return (dict(bytes=length,sha256=h.hexdigest(),flags=flags,games=games,terminal=terminal,
                 interrupted=interrupted,after_terminal=after_terminal),
            list(history),caps,size)


def conflict(state):
    """A purported finish followed by further play or an interruption."""
    return bool(state.get('terminal') and (state.get('after_terminal') or state.get('interrupted')))


def final(path, trial, args, bins, prior):
    state, lines, caps, size = inspect(path,prior)
    require(size==state['bytes'] and state['terminal'] and not state['after_terminal']
            and not state['interrupted'] and 'Finished match' in lines, 'no complete final match log')
    summary = [i for i,line in enumerate(lines) if line.startswith('Results of ')]
    require(summary,'missing fastchess summary')
    tail = lines[summary[-1]:]
    require(tail.count('Finished match')==1,'missing end of final summary')
    require('('+trial['tc']+',' in tail[0] and caps=={trial['cap']},'log clock or cap differs')
    def match(pattern):
        found = [m for s in tail if (m:=re.match(pattern,s))]
        require(len(found)==1,'missing or ambiguous fastchess summary field')
        return found[0].groups()
    elo, err = match(r'Elo: ([-+\d.]+) \+/- ([\d.]+)(?:,|$)')
    games, wins, losses, draws = map(int,match(r'Games: (\d+), Wins: (\d+), Losses: (\d+), Draws: (\d+),'))
    ptnml, = match(r'Ptnml\(0-2\): \[([\d, ]+)\]')
    llr, lo, hi = match(r'LLR: ([-+\d.]+) .*\[([-+\d.]+), ([-+\d.]+)\]')
    require(games==args.games==wins+losses+draws and state['games']>=games and
            bins==list(map(int,ptnml.split(','))) and
            sum(k*n for k,n in enumerate(bins))==2*wins+draws,'log games, points or pairs differ')
    require([float(lo),float(hi)]==trial['bounds'] and float(llr)==args.llr and
            float(elo)==args.elo and float(err)==args.err,'log estimates or bounds differ')
    require(state['flags']==args.forfeits,'log forfeits differ')
    accepted = [m[1] for s in tail if (m:=re.search(r'completed - (H[01]) was accepted',s))]
    require(accepted==([] if args.verdict=='CAP' else [args.verdict]),'log verdict differs')
    return state
