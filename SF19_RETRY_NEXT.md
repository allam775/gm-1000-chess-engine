# RETRY-next development before tournament
Previous RETRY won 11, drew 79, lost 10 vs matched upstream. This branch keeps
that configuration and tests three optional changes in isolation and together:
adaptive root aspiration (0–24 extra internal units if prior score swings),
one-ply recovery on repeated fail-high, and bounded LMR relief for promising
root alternatives. Off by default; restricted to <=250ms movetime. No NNUE
weights or tablebases changed. Existing Syzygy options retained; tables are
not installed or counted as a performance gain.
72 diagnostic positions across opening/middlegame/endgame from existing PGNs,
six configurations at 200ms each, fixed-depth invariance tests, perft and
bench, teacher 1m nodes. No tournament starts on this branch. Diagnostics
do not establish superiority; the later 1000-game tournament must use fresh
openings, matched builds and a frozen selected configuration.
