# Stage C and teacher research
Stage C independently implements a four-way cache, full reversible-history
keys, depth/age replacement, and signed bounded move history by side.
Reference: Stockfish 19's general clustered storage and history learning
concepts; no source code or neural weights copied. Stage B evaluation stays
unchanged. The tournament script uses A as the frozen Stage B baseline and B
as the Stage C candidate. Both play 100 games on the previous opening suite;
this is not a fresh independent holdout.
Separately, the teacher job labels up to 3200 deduplicated positions sampled
from the project's existing 400 PGNs at Stockfish 19 full skill, depth 12.
A small original 773-input, 64-hidden-unit residual MLP is trained using
a fixed game-level train/test split. It exports weights and evaluation errors,
not an integrated NNUE engine. Match validation is required before promotion.
