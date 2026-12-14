# Where the net42 training positions came from

Net42 used the same broad and recent lists as net41 with two added self-play generations. The additions contributed **761,545,463 training rows**. The two stages overlap. Adding their totals would double count training positions.

| Source | Training rows | Held rows | Evidence |
| --- | ---: | ---: | --- |
| G23 | 42,352,138 | 850,643 | ChessSI net37, 10,000 nodes, seed 2301. Six training shards and one held shard. The conversion log and manifests survive. The raw text was reclaimed. |
| G28 | 719,193,325 | 14,720,266 | ChessSI at 5,000 nodes, initial net41 run followed by net40. Thirteen raw manifests, 118 training shards and two held shards. |
| Full broad stage | 4,736,363,338 | 96,679,967 | 773 shards with held shards included. |
| Full recent stage | 1,989,081,047 | 40,612,235 | 342 shards with held shards included. |

The audit reconciled all 19 scattered directories, both training logs and sizes of 6,184 column files. Both stages evaluated 20 million held positions. The local training script used seed 42, the 3,072-feature threat vocabulary in the trainer at `3ac37278`, a 24-epoch first stage and a three-epoch warm start. The export SHA-256 is `dc0818877f335b1581c34e8578be0c0a824533132ed0c58bb5a1d59308c8d9a5`.

## Interrupted generation and conversion

G28 converted 863,757,409 positions and retained 733,913,591 after deduplication. Two interrupted generators had appended an earlier sequence on restart. On seed 2811, all 9,506,338 repeated position keys matched the earlier run. The same held for all 2,362,057 repeated keys on seed 2854. All 11,868,395 repeated rows had their keep flags cleared before scattering. The third restart, seed 2813, began after 60,671,052 raw rows. Its conversion only captured the first two complete shards containing 16,000,141 positions. Reported training counts already reflect this partial conversion.

The surviving evidence supports the own-games and own-search rule. The study used local scripts, generator identities and logs, manifest totals, actual column sizes, duplicate keys and the export hash. It did not reconstruct deleted source files, re-hash every byte of the historical corpus, prove global uniqueness across generations or reproduce the full training run. This is an input audit and gives no estimate of strength.

Local audit script SHA-256 `65eca963abff73278f8a5ec6c047bb3cce65d4933aaad9fdfc98ad9e79a590f4`. Local receipt SHA-256 `53a4b880864320603fc3e337b5836335b9681ce6465e716779a2fe35f20916c4`.
