# GM-1000 v0.12 — independent rebuild, stage A
This is an experimental intermediate candidate, not the finished 20,000-line engine.
No Stockfish search or neural weights were copied. The existing MIT chess-rule
library remains an external dependency and is excluded from authored LOC.

Changes:
- Occupancy-only exchange ordering for ordinary captures, preserving the exact
  legal exchange oracle for diagnostics, special moves and regression tests.
  The new estimate is deliberately never used for pruning.
- Principal-variation scout search at interior nodes, with full-window
  re-search when a move improves alpha without exceeding beta.
- TT bounds cut off only when the original search window permits it; no
  window tightening prior to bound classification.

Unfinished: independently trained evaluation, full staged move picker,
clustered TT, time manager, selective pruning experiments, comprehensive
regressions, and the required 20,000 substantive authored lines.
No strength claim until a frozen, color-balanced tournament is complete.
