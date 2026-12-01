"""GM-1000 short-time search experiments, layered over frozen RETRY.
Each option is off by default. GPL-3.0-or-later, upstream notices unchanged.
"""
import pathlib
import sys
root=pathlib.Path(sys.argv[1])
def patch(name,old,new):
    p=root/name
    s=p.read_text()
    if s.count(old)!=1:
        raise RuntimeError(f"Nonunique patch anchor: {name}: {old}")
    p.write_text(s.replace(old,new))
patch("src/engine.cpp",'    options.add("GM Retry Cap", Option(0, 0, 3));',
      '    options.add("GM Retry Cap", Option(0, 0, 3));\n'
      '    options.add("GM Adaptive Window", Option(0, 0, 1));\n'
      '    options.add("GM Retry Recovery", Option(0, 0, 1));\n'
      '    options.add("GM Root LMR Relief", Option(0, 0, 1024));')
patch("src/search.cpp",'            Value avg = rootMoves[pvIdx].averageScore;',
      '''            Value avg = rootMoves[pvIdx].averageScore;
            // Only react to a completed prior iteration, not sentinel scores.
            // Keep the ordinary narrow window in stable positions.
            if (limits.movetime && limits.movetime <= 250 && !skill.enabled()
                && int(options["GM Adaptive Window"]) && rootDepth >= 6
                && rootMoves[pvIdx].previousScoreExact
                && is_valid(rootMoves[pvIdx].previousScore)
                && !is_decisive(rootMoves[pvIdx].previousScore))
            {
                const int swing = std::abs(rootMoves[pvIdx].previousScore - avg);
                delta += std::clamp(swing / 4, 0, 24);
            }''')
patch("src/search.cpp",'                Depth adjustedDepth =\n                  std::max(1, rootDepth - gmFailedHigh - 3 * (searchAgainCounter + 1) / 4);',
      '''                // An aspiration fail-high can otherwise repeatedly retreat
                // from an iteration's nominal depth. Recover one ply after
                // multiple failures only, never exceed the requested depth.
                const int gmRecovery = limits.movetime && limits.movetime <= 250
                    && !skill.enabled() && int(options["GM Retry Recovery"])
                    && gmFailedHigh > 0 && failedHighCnt >= 2 && rootDepth >= 8 ? 1 : 0;
                Depth adjustedDepth =
                  std::max(1, rootDepth - gmFailedHigh + gmRecovery - 3 * (searchAgainCounter + 1) / 4);''')
patch("src/search.cpp",'        // Apply the computed LMR\n        if (depth >= 2 && moveCount > 1)',
      '''        // At the root, give a few plausible alternatives a little more
        // search effort. No new change to interior-node reductions.
        if (rootNode && limits.movetime && limits.movetime <= 250 && depth >= 5
            && moveCount > 1 && moveCount <= 5 && (givesCheck || capture || ss->statScore > 0))
            r -= int(options["GM Root LMR Relief"]);

        // Apply the computed LMR
        if (depth >= 2 && moveCount > 1)''')
print("RETRY-next optional experiments applied.")
