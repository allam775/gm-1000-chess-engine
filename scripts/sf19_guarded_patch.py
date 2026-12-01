"""Guarded search options over exact SF19 derivative. Defaults preserve legacy logic."""
import pathlib,sys
root=pathlib.Path(sys.argv[1])
def patch(file,old,new):
    p=root/file;s=p.read_text();assert s.count(old)==1,(file,old);p.write_text(s.replace(old,new))
patch("src/engine.cpp",'    options.add("GM Root LMR Relief", Option(0, 0, 1024));',
'''    options.add("GM Root LMR Relief", Option(0, 0, 1024));
    options.add("GM Guarded Search", Option(0, 0, 1));
    options.add("GM Clock Search", Option(0, 0, 1));''')
p=root/"src/search.cpp";s=p.read_text()
# Leave the original short fixed-time path intact. Clock search is explicit opt-in.
old="limits.movetime && limits.movetime <= 250"
new='''((limits.movetime && limits.movetime <= 250)
                    || (int(options["GM Clock Search"]) && limits.use_time_management()
                        && !limits.movetime && !limits.nodes && !limits.depth && !limits.mate
                        && !limits.infinite && !limits.ponderMode && limits.time[WHITE] >= 1000
                        && limits.time[BLACK] >= 1000))'''
assert s.count(old)==5,s.count(old)
s=s.replace(old,new);p.write_text(s)
patch("src/search.cpp",'? std::min(failedHighCnt, gmRetryCap) : failedHighCnt;',
'''? std::min(failedHighCnt, int(options["GM Guarded Search"])
                          ? std::max(2, gmRetryCap) : gmRetryCap) : failedHighCnt;''')
patch("src/search.cpp",'&& gmFailedHigh > 0 && failedHighCnt >= 2 && rootDepth >= 8 ? 1 : 0;',
'''&& gmFailedHigh > 0 && failedHighCnt >= 2 && rootDepth >= 8
                    && (!int(options["GM Guarded Search"])
                        || (failedHighCnt >= 3 && rootDepth >= 10
                            && rootPos.count<ALL_PIECES>() > 12)) ? 1 : 0;''')
patch("src/search.cpp",'                delta += std::clamp(swing / 4, 0, 24);',
'''                const int cap = int(options["GM Guarded Search"]) ? 16 : 24;
                delta += std::clamp(swing / 4, 0, cap);''')
patch("src/search.cpp",'            r -= int(options["GM Root LMR Relief"]);',
'''        {
            const int relief = int(options["GM Root LMR Relief"]);
            if (!int(options["GM Guarded Search"]))
                r -= relief;
            // pos is after the candidate move. Do not promote tactical
            // alternatives indiscriminately or turn a reduction into an extension.
            else if (pos.count<ALL_PIECES>() > 12 && !ss->inCheck && !capture
                     && !givesCheck && ss->statScore > 0 && r > 0)
                r -= std::min(r, std::min(relief, 256));
        }''')
print("Guarded search and opt-in clock mode patched; upstream time manager unchanged.")
