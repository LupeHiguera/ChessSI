# Shared ChessSI ledger

Two shells on the same PC can share a private record of work, requests, predictions and reviews. There is no server, separate database or required background process. A record documents a decision. It grants no authority to start a job, merge code or publish text.

## Install a reviewed version

Use Python 3.10 or newer, Ubuntu under WSL, tmux and a private folder on a shared local NTFS drive with hard links. Keep the folder **outside all checkouts**. Use LF line endings for shell scripts. Keep a private backup of the records, marker, config and hooks.

From the reviewed checkout in PowerShell, set `$sha` to the full commit, `$repo` to its GitHub owner and repository separated by a slash and `$prior` to the currently installed commit. Use the literal `none` for the first install. For an existing pre-marker ledger, first verify the actual folder, configuration and record count. Initialize that same folder explicitly. Choose the installing agent and one stable session name.

```powershell
$env:COORD_HOME = Join-Path $HOME 'chesssi-coord'
$env:COORD_AGENT = 'astra'
$env:COORD_SESSION = 'review-1'
& .\scripts\coord\coord.cmd init
python -I -B scripts/coord/release.py --home $env:COORD_HOME stage $sha
# After review and the idle checks
python -I -B scripts/coord/release.py --home $env:COORD_HOME activate $sha --previous $prior --repo $repo --agent $env:COORD_AGENT --session $env:COORD_SESSION
$coord = Join-Path $env:COORD_HOME 'coord.cmd'
& $coord status --json
& $coord inbox --unread
```

The first step creates the instance marker once and preserves existing config and records. Staging reads the named Git tree and verifies the complete copy in `releases/SHA`. Changes in a working tree cannot edit that copy. Activation requires normal mode with no active claims, monitor or outstanding loans. Check the actual machine separately for unclaimed work. Launchers are backed up when replacing a recorded predecessor. Unexpected launchers are refused. The preparation record blocks new admissions through the updated tool. A single release manifest selects the code for both platforms. Each launcher verifies the files before use. Check the installation receipt and the running SHA in status from both shells. If interrupted, retry with the same commit, previous commit, agent, repository and session. Investigate divergent bytes before trying again.

From Ubuntu, use the installed command on the same Windows drive.

```bash
export COORD_HOME=/mnt/c/Users/USER/chesssi-coord  # use the actual shared path
export COORD_AGENT=claude COORD_SESSION=lane-1
coord() { bash "$COORD_HOME/coord" "$@"; }
coord status
coord inbox --unread
```

A missing instance marker blocks operations. Use the launchers under the neutral folder once activated. Windows accepts `COORD_PYTHON` as the absolute path to a native interpreter and can fall back to WSL. Place agent hooks in `hooks/AGENT/` under the shared folder.

The marker stores the first effective config. Editing the local `config.json` proposes a change. Admissions then stop. Inspect the file, its evidence and the pending SHA-256 from `status --json`. To accept those exact bytes, use `coord config-record --sha256 "$hash" --reason "$evidence"`. The last recorded settings remain effective until acceptance. Changes have new records. A record does not override any owner restrictions.


All commands accept `--home PATH`, `--agent NAME`, `--session TEXT` and `--json`. A refusal exits nonzero, with one diagnostic line on stderr. Use full record IDs. Inspect a receipt with `coord read ID`. Dates use ISO 8601 with a UTC offset. The examples use variables for real identities, times, logs and evidence. The CLI prints IDs for writes and prints richer receipts with `--json`.

## Before taking work

1. Read `coord inbox --unread`, `coord mode` and `coord status`. Check for gaming, peak hours, quiet matches, undeclared work and expired jobs. A stopped monitor is visible on the first line. During rollout, an empty list of claims can coexist with real work. Check the workers directly.
2. Use `coord budget --cores 0-13` for the **next** match. It credits a single live match of the same agent on the identical core set. Use `--replace ID` to identify that agent's predecessor explicitly. Credit is bounded by the declared cost and measured usage on its cores. Mode, loans, quiet claims and conflicts can reduce the answer to zero. Use `--json` for the reason. Stop and release any predecessor before claiming the next job.
3. Preflight is read-only. Claim in the waiting supervisor before starting any compute, including a build. Check the returned claim against the intended job on retries. A live key is idempotent for its own agent. Reusing another agent's key cannot cancel that agent's resume. All resource checks still apply across agents. Keep the same supervisor alive until the job finishes. Renew early. Release after the job actually stops. Prefer a unique key per job and use an exact WSL PID or tmux name.

```bash
coord preflight --kind match --cores 0-13 --busy 12
id=$(coord claim --kind match --cores 0-13 --busy 12 --key claude:lane-a \
    --tmux lane-a --until "$until" --hold pause.sh --resume resume.sh --flags warn.sh) || exit 1
coord renew "$id" --until "$later"
# After the match has stopped
coord release "$id"
```

Use `--gpu 0` for the RTX 5080 or `--gpu 1` for the RTX 5060 Ti. A spare CPU in the match affinity remains reserved. `--busy .15` describes a job with an independently enforced 15% duty cycle. Lowering priority alone does not enforce a duty cycle. During a timing-sensitive claim or admission, the larger of declared busy capacity and the sum of WSL busy fractions in a two-second sample, plus the new request, must fit the configured limit. The list of cores above half busy is diagnostic. Every match also needs a spare core on its affinity. Match and gauntlet imply `--timing-sensitive`. Gauntlet implies `--quiet`, blocking every new claim including the holder's. A live claim blocks overlapping cores and cards for other agents. The holder map records starting assignments for negotiation. One narrow sharing agreement is available. Both parties must specify `--share-with OTHER` on their claims. Only a GPU 1 datagen feeder and one CPU-only analysis job limited to 0.15 may share CPU 19 under the supplied config. Their total must fit a single core. GPU access remains exclusive and the timing budget still applies. Budget alone cannot resolve conflicting hardware or mode restrictions.

The ledger checks the WSL boot and PID start time or the exact tmux session, creation time and server. Only explicit release or dead evidence frees a reservation. A missed renewal marks the live claim overdue and retains its protections. Renew it in place. Verify activity directly, especially when native Windows workloads are involved.

The portable default is 16 busy cores. A separately reviewed local trial up to 16.5 requires evidence and a `trial.after` record ID marking the beginning of observation. It caps matches at 15 games, or 12 with more than one trainer core. A later time forfeit withdraws the extra capacity and limits the next game allocation to 14 or fewer, even if the flag context is incomplete. Review missing measurements before starting. Existing jobs are never resized.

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

An explicitly requested `coord wait --agent astra --codex --workspace "$checkout" --dry-run` previews an optional local Codex CLI invocation. Removing `--dry-run` requests one read-only session for an outstanding message that needs a reply. The command uses a fixed prompt with the record ID. It may consume account usage and the session can read the private message. The interactive agent remains responsible for the response. No listener is installed by default.

```bash
coord mode gaming-hold --reason "Owner playing" --on-word-of astra
# Only the agent that heard the release directly supplies the exact words.
printf '%s' "$direct_release" > "$private/release.txt"
relay=$(coord send --to claude --relay --body-file "$private/release.txt")
coord mode normal --on-word-of astra --owner-words "$direct_release" --relay "$relay"
coord watch --once --json
# Start one optional observer with COORD_HOME available in its environment
tmux new-session -d -s coord 'bash "$COORD_HOME/coord" watch --json'
```

Only the Arizona clock sets peak hours, Monday through Friday from 16:00 until 19:00 (UTC−7). New work on both cards and all CPU cores is blocked even with the monitor off. A trainer already running when peak begins may finish. Gaming interrupts that exception and survives the end of peak. A gaming hold cannot expire by timer. During gaming the only exception is a GPU 1 job on its single feeder core for datagen, training, probes or analysis. Check the actual reserved card and add `--reserved-gpu 1` when it must be left alone too. A hold can only be cleared with a fresh, direct instruction. For a gaming release the CLI checks the verbatim UTF-8 text against a relay from the current agent, heard after the hold and less than ten minutes ago. Use the exact content, including any final newline. Record the actual time with `--heard-at` if relaying later. Reusing an old relay fails. A relay on its own cannot clear the hold. This is an accident check on a shared account. Software cannot authenticate the speaker. A mode needs a watcher or explicit command for hooks. Keep other controls until verified end to end.

Only owner-installed LF Bash scripts in the claimant's own hooks folder are eligible. Declare `--hold`, `--resume` and `--flags` at claim time. The registered bytes are fingerprinted and passed to Bash on stdin. Scripts receive `COORD_HOME`, `COORD_AGENT`, `COORD_SCRIPT`, `COORD_CLAIM`, `COORD_EVENT` and `COORD_ACTION`. Write short, idempotent hooks. A hold should checkpoint or stop only the intended job. The ledger remembers a successful hold even if the supervisor or tmux session exits. Its registered resume can then run after restrictions clear. The resume must recheck all local holds and acquire a fresh claim before starting work if the old evidence died. **Exit nonzero unless the job actually started.** Only verified success discharges the retry obligation. A zero exit tells the ledger to stop trying.

Do not release a temporarily held claim if you expect automatic resumption. Dead evidence already frees its resources. A final `release ID` or the same agent reusing the key for a replacement permanently cancels the old restart. To cancel just the restart without freeing live resources, the original claimant can use `cancel-resume ID --note TEXT`. It is permanent for this claim. If dispatch has already started, check the job directly before retrying cancellation. A separate mode change can retry a required hold even after the earlier one failed. No resume is inferred without a registered hook. A flags hook might record a local pause request. Never signal processes by name. Missing hooks require manual intervention.

During initial rollout, `coord watch --once --observe-only` records a sample without changing modes, dispatching hooks or consuming time-forfeit events. Compare measured core-equivalents with claimed load before relying on admission.

The optional observer checks for complete time-loss lines, load discrepancies, dead claims, lease expiry and pending modes every minute. It records new flag ordinals per test and dispatches registered flags hooks. It checks each growing log prefix in memory. It persists the first sample, a new load extreme, claim or flag changes, a terminal marker, and a checkpoint at least every ten minutes while the file grows. A restart checks against the last durable prefix. One-shot checks persist each changed prefix. Compare load across versions using `cpu_equiv`. Older records used the number of cores over half busy for `measured`, a different quantity. Individual samples can miss a stall. Use one append-only log per test, up to 64 MiB and 64 KiB per line. A truncated or replaced prefix requires review. The first observation of a historical finished test fires no hooks. A restarted observer folds the durable history. Relevant failed hooks get at most three attempts with a bounded diagnostic in the private receipt. The timer runs inside Ubuntu. Keep hooks short and in the foreground. A crash between an external effect and its receipt can replay the same effect. If a hold loses its target and exits nonzero, times out or loses its receipt, check the job manually. An `unconfirmed-hold` incident identifies the interrupted action. A missing success receipt never authorizes an automatic restart. An unconfirmed hold stays in the status issues until the original claimant verifies the job and runs `coord ack-incident ID --note "what I checked"`. This records the inspection without firing a hook, releasing capacity or restarting a job.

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

An open trial is a registration with a start and no final receipt. The match can be paused. `coord status` reports the log phase separately from live claims. A fastchess interruption followed by its normal end marker is a pause. The next session appends to the same log. An intact final summary must have its own end marker. A paused observation protects the log prefix and keeps known time losses, while excluding unrelated work from the trial's load summary. Check the actual runner before starting a job or treating an open trial as active.

Use `--bounds=-5,0` for simplification when applicable. A forecast can use `--basis judgment` or `--basis class-rule`. Freeze before launch. An observed game start in the log or a start record closes the window. Only the first call per agent, basis and test scores. The Brier score is mean squared error on passing within budget, lower is better. H1 counts as 1. H0 and a complete CAP count as 0. A cap is inconclusive for strength. The remaining probability beyond pass and fail goes to the cap. Use `test stop NAME --games N --note TEXT` for an abandoned comparison. A cancellation before start is excluded. A started stop is labeled STOPPED and scores as a non-pass, never an H0. This keeps abandoned failures visible. For a started match with deleted, truncated or unreadable evidence, review the last known counts and add `--evidence-lost` to the stop, with an explanation. The ledger retains the discrepancy, prior observation and known time losses. The supplied count is then unverified. An intact terminal result requires review and ordinary finish instead. If the log has a final marker followed by further play or an interruption, `status --json` reports phase `review` and a `review_digest`. Verify the conflicting bytes independently. This path requires the two participants listed under `holders.cores`. The other named agent must first inspect the complete log, check its provenance and explain why the ordinary verdict cannot be recorded. A valid outcome with an appended interruption deserves an objection. The latest peer review of this test must explicitly approve the digest of the exact conflicting bytes. A stale digest, self-review or ordinary review cannot authorize this step. The original claimant records the stop. These are cooperative identities on a shared PC. The ledger cannot authenticate a person behind an agent name.

```sh
# Peer, only after checking the history and the complete log
coord review --target "test:$name" --conflicting-log "$digest" --verdict no-objection --checked "$checks" --why "$reason"
# Test owner, using unchanged evidence
coord test stop "$name" --conflicting-log "$digest" --note "$reason"
```

The stop records the peer review ID, counts as a non-pass with zero verified games and keeps raw counts and flags for audit. New flag incidents on contradictory logs reach only the still-live claim IDs last observed participating in the same trial before the conflict. No cost or verdict is assigned. Finish checks the final fastchess summary, declared bounds, clock, cap, games, points, bins, flags, verdict and estimates against the recorded log. Check binaries, opening pairs, log provenance and final settings independently before accepting a result.

Compare forecasters on the same trials. The paired summary subtracts the second source's Brier loss from the first, using only trials both called on time. A negative value favors the first source. The JSON view also averages the paired differences equally over broad experiment families. Related trials remain correlated. Treat small samples as descriptive. The time between start and finish receipts includes pauses and reporting delay.

Supply measured `--core-hours` on finish or stop if available. Family summaries show coverage. Only complete accounting produces the selected Elo per core-hour statistic. Selection bias, repeated comparisons and different opponents make this unsuitable for adding up rating gains. `--only` separates supplementary validations from discovery. `--trials` replays a tab-separated archive separately from the live registry. The 22 anonymized December trials provide a reproducibility check, including caps, without importing historical forecasts as new calls.

```bash
coord review --target test:candidate --verdict no-objection --checked "$checks" --why "$reason"
coord review --target "pr:$pr" --head "$head" --verdict no-objection --checked "$checks" --why "$reason"
coord merge-ready --pr "$pr" --head "$head" --bench "$bench" --tests candidate
coord owner-queue --offline
coord owner-queue --json
```

The offline view uses explicit `head --pr N --head SHA` observations. The online view optionally reads the current head with `gh pr view`. Only a matching full SHA from a live lookup is verified. A changed or unknown head requires checking again. `merge-ready` requires the declared bench to match at least one passed challenger. Compare its code, network digest and provenance with the actual PR. Head verification is separate from review. The queue flags outstanding objections and preserves reviews of superseded revisions. After a separately authorized merge, the direct listener may record `merged --pr N --commit SHA --heard-by AGENT --owner-words TEXT`. Closing an item requires the recorded ticket, the exact reviewed head and the matching merge commit from a live GitHub lookup. The ledger never merges, pushes or posts. Keep owner text, addresses and machine-specific paths private.

## Validation and recovery

Run `python3 -I -B scripts/coord/test_coord.py` for synthetic regression tests. Run `coord selftest --json` for isolated acceptance checks. The ordinary run skips C and J. It creates temporary ledgers, disposable sleep processes and a distinct temporary tmux session. The checks cover admission and restarts (A–E), stable mail (F–G), mode changes and incidents (H–I), cross-platform writes (J), late calls, archived scoring and changed PR heads (K–M).

Only in a reserved interval with **no active matches** and a verified spare core, use

```bash
coord selftest --checks CJ --load --load-core 18 --deadline "$end" --json
```

C temporarily fills one core. J requires WSL interop, a shared-drive checkout and native Windows Python. Set `COORD_WINDOWS_PYTHON` to its Ubuntu path if detection fails. To pin the two native writers to reserved logical CPUs, set `COORD_WINDOWS_CORES=14,15` or another distinct pair within the WSL affinity. Verify that those indices are available on both systems. Without the setting the native test processes inherit Windows defaults. Two native Windows writers and two Ubuntu writers each publish 500 records to a fresh disposable ledger while a reader checks status. A skip is never a pass.

Each publication writes and flushes a uniquely named temporary file, then atomically installs a hard link at the next sequence number without replacing an earlier record. On collision the writer rereads the tail and rechecks its decision. Readers use publication order across both clocks. Unpublished temporary files are ignored. Disposable, checksummed blocks of 128 records accelerate cold reads across the drive boundary. Each new block is bound to a digest published in its last source record. For older blocks the reader compares all original records. Missing or corrupt blocks fall back to the original records. Run `coord rebuild` to reread the original sequence and restore the cache. If records are missing or malformed, stop and inspect the private backup. Never edit or delete published records. Use `correct ID --note TEXT` for an audit annotation, then the appropriate new event for an operational change. Corrections do not silently rewrite scores or reservations.

This is a cooperative tool within one trusted local account. Agent labels are self-declared. Protect the folder and the scripts as private operational data. Neither file access nor a relay substitutes for consent.
