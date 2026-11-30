# Stage B strategic evaluation experiment
Frozen baseline: 15b305cbca6c63b71390048e7e449a5566ebe09f.
Stage B adds a handcrafted tapered strategic bonus; the underlying stage A search
is unchanged. No neural network or external weights. Do not promote before A/B.
The 50 opening FENs are reused from the existing audit suite, including the five
stage A pilot positions. Report the other 45 separately; they are not a globally
unseen holdout. Each arm plays 100 games against official Stockfish 19 Skill 5,
one opponent thread, 16 MB opponent hash, 0.2 seconds nominal per move, both colors.
Count only actual terminal board wins. Time limits are nominal UCI movetime, not
strict forfeiture. Errors and move-cap games remain incomplete. Replays check PGNs.
