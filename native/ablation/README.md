# Isolated ablation of the failed Stage C experiment
Stage B remains the selected reference; this branch is diagnostic only.
Cache-only = Stage C's clustered cache with Stage B's original quiet history.
History-only = Stage B's original single-entry cache with Stage C's signed history updates.
No other evaluation or search changes are intended. Each arm plays 100 games,
same 50 reused opening positions, both colors, nominal 200 ms per move,
Stockfish 19 Skill 5 one thread and 16 MB hash.
This is a diagnostic reuse of the existing suite, not an independent holdout.
Retain actual terminal results and independently replay all PGNs.
