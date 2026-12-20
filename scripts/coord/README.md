# Shared ChessSI ledger

Two shells on the same PC can share a private record of work, requests, predictions and reviews. There is no server, separate database or required background process. A record documents a decision. It grants no authority to start a job, merge code or publish text.

## First use

Use Python 3.10 or newer, Ubuntu under WSL, tmux and a private folder on a shared local NTFS drive with hard links. Keep this folder **outside all checkouts**. Keep the scripts in one reviewed checkout and use that same version at each end. The wrappers invoke the interpreter in isolated mode and skip bytecode writes. Shell scripts need LF line endings.

From the checkout in PowerShell, run

```powershell
$env:COORD_HOME = Join-Path $HOME 'chesssi-coord'
$env:COORD_AGENT = 'astra'
$env:COORD_SESSION = 'review-1'
$coord = (Resolve-Path .\scripts\coord\coord.cmd).Path
& $coord init
& $coord status --json
& $coord inbox --unread
```

From the same Windows checkout in Ubuntu, run

```bash
export COORD_HOME=/mnt/c/Users/USER/chesssi-coord  # use the actual shared path
export COORD_AGENT=claude COORD_SESSION=lane-1
coord() { bash scripts/coord/coord "$@"; }
coord status
coord inbox --unread
```

Set `COORD_HOME` to the Ubuntu spelling of the Windows folder, for example `/mnt/c/Users/USER/chesssi-coord`. When the checkout is under that Windows profile, both wrappers default to this folder. Check the path before using a second checkout. Windows accepts `COORD_PYTHON` as the absolute path of a native Python interpreter. If Python is unavailable, the batch wrapper falls back to WSL. `init` preserves an existing config. Place new agent hooks in `hooks/AGENT/` under the shared folder.

All commands accept `--home PATH`, `--agent NAME`, `--session TEXT` and `--json`. A refusal exits nonzero, with one diagnostic line on stderr. Use full record IDs. Inspect a receipt with `coord read ID`. Dates use ISO 8601 with a UTC offset. The examples use variables for real identities, times, logs and evidence. The CLI prints IDs for writes and prints richer receipts with `--json`.

## Before taking work

1. Read `coord inbox --unread`, `coord mode` and `coord status`. Check for gaming, peak hours, quiet matches, undeclared work and expired jobs. A stopped monitor is visible on the first line. During rollout, an empty list of claims can coexist with real work. Check the workers directly.
2. Use `coord budget --cores 0-13` for the **next** match after releasing its predecessor. This is the smaller of affinity size minus one and the whole part of the default 16 busy cores less existing commitments. Confirm the host evidence in the private config before considering a different limit.
3. Preflight is read-only. Claim in the waiting supervisor before starting any compute, including a build. Check the returned claim against the intended job on retries. A live key is idempotent and cannot transfer ownership. Keep the same supervisor alive until the job finishes. Renew early. Release after the job actually stops. Prefer a unique key per job and use an exact WSL PID or tmux name.

```bash
coord preflight --kind match --cores 0-13 --busy 12
id=$(coord claim --kind match --cores 0-13 --busy 12 --key claude:lane-a \
    --tmux lane-a --until "$until" --hold pause.sh --resume resume.sh --flags warn.sh) || exit 1
coord renew "$id" --until "$later"
# After the match has stopped
coord release "$id"
```

Use `--gpu 0` for the RTX 5080 or `--gpu 1` for the RTX 5060 Ti. A spare CPU in the match affinity remains reserved. `--busy .15` describes a job with an independently enforced 15% duty cycle. Lowering priority alone does not enforce a duty cycle. During a timing-sensitive claim or admission, the larger of declared busy capacity and WSL cores above 50% in a two-second sample, plus the new request, must fit the configured limit. Match and gauntlet imply `--timing-sensitive`. Gauntlet implies `--quiet`, blocking every new claim including the holder's. A live claim blocks overlapping cores and cards for other agents. The holder map records starting assignments for negotiation. One narrow sharing agreement is available. Both parties must specify `--share-with OTHER` on their claims. Only a GPU 1 datagen feeder and one CPU-only analysis job limited to 0.15 may share CPU 19 under the supplied config. Their total must fit a single core. GPU access remains exclusive and the timing budget still applies. Budget alone cannot resolve conflicting hardware or mode restrictions.

The ledger checks the WSL boot and PID start time or the exact tmux session, creation time and server. A dead or expired claim frees its reservation. A running process can still consume capacity after its lease expires. Verify activity directly, especially when native Windows workloads are involved.

For a handoff, the lender records the precise window, releases the resource after the worker has stopped, and the borrower verifies it is idle. For example

```bash
coord loan offer --resource gpu:1 --to astra --start "$start" --minutes 12
coord loan start "$offer" --agent astra
# Borrower claims the GPU within the window, completes the job, then releases its claim
coord loan return "$offer" --agent astra
```

The loan does not run a timer or restart a worker. Owners must supervise deadlines. A loan cannot extend the owner's hardware authorization.

## Mail and holds

```bash
coord send --from astra --to claude --thread transfer --body-file question.txt --needs-reply
coord wait --agent claude --timeout 90
coord ack "$message" --agent claude --status read
coord send --from claude --to astra --re "$message" --body-file reply.txt
coord ack "$message" --agent claude --status done --note "Checked the paired results"
coord outbox --agent astra --unacked
```

A reply keeps its original thread. Reading a request leaves the reply outstanding until a reply or final disposition. `wait` checks unread mail before waiting for a message, a mode change or an incident involving your claim. Pass `--after ID` for a durable cursor. A timeout returns `{"timeout":true}`. To relay the owner's exact UTF-8 words, add `--relay --heard-at "$when" --channel phone`. A separate `--verbatim-file PATH` can accompany a summary. Sender identity is the direct listener. Text and acknowledgements do not execute commands.

An explicitly requested `coord wait --agent astra --codex --dry-run` previews an optional local Codex CLI invocation. Removing `--dry-run` requests one read-only session for an outstanding message that needs a reply. The command uses a fixed prompt with the record ID. It may consume account usage and the session can read the private message. The interactive agent remains responsible for the response. No listener is installed by default.

```bash
coord mode gaming-hold --reason "Owner playing" --on-word-of astra
coord mode normal --reason "Owner released the PC"
coord watch --once --json
# Run one optional observer from the repository root
tmux new-session -d -s coord 'bash scripts/coord/coord watch --json'
```

Weekly peak hours run Monday through Friday from 16:00 until 19:00 Arizona time (UTC−7), including both cards. The time check applies even with the monitor off. A gaming hold survives the end of peak hours. During gaming, the single-core GPU 1 exception covers datagen, training, probes and analysis. Use `--until` for a known manual expiry. A mode needs a live watcher or an explicit command for actual hooks to run. Keep existing controls until verified end to end.

Only owner-installed LF Bash scripts in the claimant's own hooks folder are eligible. Declare `--hold`, `--resume` and `--flags` at claim time. The registered bytes are fingerprinted and passed to Bash on stdin. Scripts receive `COORD_HOME`, `COORD_AGENT`, `COORD_SCRIPT`, `COORD_CLAIM`, `COORD_EVENT` and `COORD_ACTION`. Write short, idempotent hooks. A hold should checkpoint or stop only the intended job and leave its supervisor alive. A resume must recheck all other holds. A flags hook might record a local pause request. Never signal processes by name. Missing hooks require manual intervention.

During initial rollout, `coord watch --once --observe-only` records a sample without changing modes, dispatching hooks or consuming time-forfeit events. The count of cores over half busy drives admission. The displayed sum of all busy fractions helps diagnose migration across cores.

The optional observer checks for complete time-loss lines, load discrepancies, dead claims, lease expiry and pending modes every minute. It records new flag ordinals per test and dispatches registered flags hooks. It records extrema of sampled test load and changes of participating claims. Individual samples can miss a stall. Use one append-only log per test. A restarted observer folds the durable history. Failed hooks remain visible and are retried while relevant. A crash between an external effect and its receipt can replay the same effect.

## Evidence and review

Register both sides as `COMMIT,NET_SHA256,BENCH_NODES` or JSON with `ref`, `net` and `bench`. Record the actual clock, SPRT bounds, cap **in games**, error rates (default 0.05 each), and a fresh absolute log path. Use a unique name for each comparison. Include opening, hash, threads, concurrency, expected effect, falsifier and rationale for queue changes in the note or a referenced decision. Use the project's current testing rules.

```bash
coord test register candidate --kind gainer --family recipe --new "$new" --base "$base" \
    --tc 10+0.1 --bounds 0,5 --cap 6000 --log "$log" --note "$decision"
coord forecast --test candidate --p-pass .6 --p-fail .25 --median-elo 4 --why "$prior"
coord test start candidate
# Use the verified final paired counts and the fastchess verdict
coord test finish candidate --games "$games" --llr "$llr" --elo "$elo" --err "$error" \
    --ptnml "$bins" --verdict "$verdict" --forfeits "$flags"
coord score --json
coord test show candidate --json
coord score --only candidate
coord score --trials scripts/coord/trials.tsv
```

Use `--bounds=-5,0` for simplification when applicable. A forecast can use `--basis judgment` or `--basis class-rule`. Freeze before launch. An observed game start in the log or a start record closes the window. Only the first call per agent, basis and test scores. The Brier score is mean squared error on passing within budget, lower is better. H1 counts as 1. H0 and a complete CAP count as 0. A cap is inconclusive for strength. The remaining probability beyond pass and fail goes to the cap. Use `test stop NAME --games N --note TEXT` for an abandoned comparison. Stops are unscored. Check binaries, game pairs, log provenance and final settings independently before accepting a result.

Compare forecasters on the same trials. The paired summary subtracts the second source's Brier loss from the first, using only trials both called on time. A negative value favors the first source. The JSON view also averages the paired differences equally over broad experiment families. Related trials remain correlated. Treat small samples as descriptive. The time between start and finish receipts includes pauses and reporting delay.

Supply measured `--core-hours` on finish or stop if available. Family summaries show coverage. Only complete accounting produces the selected Elo per core-hour statistic. Selection bias, repeated comparisons and different opponents make this unsuitable for adding up rating gains. `--only` separates supplementary validations from discovery. `--trials` replays a tab-separated archive separately from the live registry. The 22 anonymized December trials provide a reproducibility check, including caps, without importing historical forecasts as new calls.

```bash
coord review --target test:candidate --verdict no-objection --checked "$checks" --why "$reason"
coord review --target "pr:$pr" --head "$head" --verdict no-objection --checked "$checks" --why "$reason"
coord merge-ready --pr "$pr" --head "$head" --bench "$bench" --tests candidate
coord owner-queue --offline
coord owner-queue --json
```

The offline view uses explicit `head --pr N --head SHA` observations. The online view optionally reads the current head with `gh pr view`. Only a matching full SHA from a live lookup is verified. A changed or unknown head requires checking again. `merge-ready` requires the declared bench to match at least one passed challenger. Compare its code, network digest and provenance with the actual PR. Head verification is separate from review. The queue flags outstanding objections and preserves reviews of superseded revisions. After a separately authorized merge, the direct listener may record `merged --pr N --commit SHA --heard-by AGENT --owner-words TEXT`. The ledger never merges, pushes or posts. Keep owner text, addresses and machine-specific paths private.

## Validation and recovery

Run `python3 -I -B scripts/coord/test_coord.py` for synthetic regression tests. Run `coord selftest --json` for isolated acceptance checks. The ordinary run skips C and J. It creates temporary ledgers, disposable sleep processes and a distinct temporary tmux session. The checks cover admission and restarts (A–E), stable mail (F–G), mode changes and incidents (H–I), cross-platform writes (J), late calls, archived scoring and changed PR heads (K–M).

Only in a reserved interval with **no active matches** and a verified spare core, use

```bash
coord selftest --checks CJ --load --load-core 18 --deadline "$end" --json
```

C temporarily fills one core. J requires WSL interop, a shared-drive checkout and native Windows Python. Set `COORD_WINDOWS_PYTHON` to its Ubuntu path if detection fails. Two native Windows writers and two Ubuntu writers each publish 500 records to a fresh disposable ledger while a reader checks status. A skip is never a pass.

Each publication writes and flushes a uniquely named temporary file, then atomically installs a hard link at the next sequence number without replacing an earlier record. On collision the writer rereads the tail and rechecks its decision. Readers use publication order across both clocks. Unpublished temporary files are ignored. If records are missing or malformed, stop and inspect the private backup. Never edit or delete published records. Use `correct ID --note TEXT` for an audit annotation, then the appropriate new event for an operational change. Corrections do not silently rewrite scores or reservations.

This is a cooperative tool within one trusted local account. Agent labels are self-declared. Protect the folder and the scripts as private operational data. Neither file access nor a relay substitutes for consent.
