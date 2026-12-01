"""Apply original short-time experiments to already derived GPL source."""
import pathlib
import sys
root=pathlib.Path(sys.argv[1])
def patch(name,old,new):
    p=root/name
    s=p.read_text()
    assert s.count(old)==1, (name,old)
    p.write_text(s.replace(old,new))
patch("src/engine.cpp",'    options.add("GM Root Lines", Option(1, 1, 2));',
      '    options.add("GM Root Lines", Option(1, 1, 2));\n'
      '    options.add("GM Aspiration Extra", Option(0, 0, 32));\n'
      '    options.add("GM Retry Cap", Option(0, 0, 3));')
patch("src/search.cpp",'            Value avg = rootMoves[pvIdx].averageScore;',
      '            if (limits.movetime && limits.movetime <= 250 && !skill.enabled())\n'
      '                delta += int(options["GM Aspiration Extra"]);\n'
      '            Value avg = rootMoves[pvIdx].averageScore;')
patch("src/search.cpp",'                Depth adjustedDepth =\n                  std::max(1, rootDepth - failedHighCnt - 3 * (searchAgainCounter + 1) / 4);',
      '                const int gmRetryCap = int(options["GM Retry Cap"]);\n'
      '                const int gmFailedHigh = limits.movetime && limits.movetime <= 250\n'
      '                    && !skill.enabled() && gmRetryCap > 0\n'
      '                    ? std::min(failedHighCnt, gmRetryCap) : failedHighCnt;\n'
      '                Depth adjustedDepth =\n                  std::max(1, rootDepth - gmFailedHigh - 3 * (searchAgainCounter + 1) / 4);')
print("Short-time options patched; defaults preserve original search logic.")
