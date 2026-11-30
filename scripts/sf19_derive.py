"""Reproduce the GM-1000 derivative from the exact uploaded Stockfish 19 source.
Stockfish is GPL-3.0-or-later; all upstream notices remain intact.
"""
import hashlib
import pathlib
import sys

ROOT=pathlib.Path(sys.argv[1])
EXPECTED={
    "src/search.cpp":"a934524dd2f386ec38cdf95b7b2e41cecdc85c9b17e12c0668621e6ae16be28a",
    "src/misc.cpp":"9a5a58e3404afc0a30de142b1b81049877b42cee308379654253c593b9e14513",
    "src/engine.cpp":"15c87f0b4ac5741d9b4f287cd7420a8599bda4193b2e0209fb0f7f9beb16960b",
}
for name,expected in EXPECTED.items():
    actual=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
    if actual!=expected:
        raise SystemExit(f"Unexpected upstream {name}: {actual}")

def replace(name,old,new):
    p=ROOT/name
    data=p.read_text()
    if data.count(old)!=1:
        raise SystemExit(f"Patch anchor not unique: {name}")
    p.write_text(data.replace(old,new))

replace("src/misc.cpp",'ss << "Stockfish " << version',
        'ss << "GM-1000 SF19-derived " << version')
replace("src/engine.cpp",'    options.add("Skill Level", Option(20, 0, 20));',
        '    options.add("Skill Level", Option(20, 0, 20));\n'
        '    options.add("GM Draw Margin", Option(0, 0, 100));\n'
        '    options.add("GM Root Lines", Option(1, 1, 2));')

# A root-only experiment. Do not perturb the recursive evaluation, hash,
# NNUE, pruning, tablebase values, or the opponent's skill implementation.
# A positive margin enables draw avoidance only among already searched,
# near-equal exact PV alternatives. Internal units are not calibrated cp.
anchor='    main_manager()->bestPreviousScore        = bestThread->rootMoves[0].score;'
code=r'''    // GM-1000 experimental root policy (GPL-3.0-or-later).
    // Disabled by default. Requires MultiPV >= 2 and full-strength search.
    // An immediate claimable draw may be declined only for a near-equal
    // non-drawing alternative; never replace a proven decisive result.
    const int gmMargin = int(options["GM Draw Margin"]);
    auto& gmMoves = bestThread->rootMoves;
    if (gmMargin > 0 && !skill.enabled() && int(options["GM Root Lines"]) >= 2
        && gmMoves.size() >= 2 && !gmMoves[0].is_inexact()
        && std::abs(gmMoves[0].score) <= gmMargin)
    {
        auto immediateDraw = [&](Move m) {
            StateInfo next;
            rootPos.do_move(m, next);
            const bool stalemate = !rootPos.checkers() && !MoveList<LEGAL>(rootPos).size();
            const bool draw = rootPos.is_draw(1) || stalemate;
            rootPos.undo_move(m);
            return draw;
        };
        if (immediateDraw(gmMoves[0].pv[0]))
        {
            const usize examined = std::min(usize(int(options["GM Root Lines"])), gmMoves.size());
            for (usize i = 1; i < examined; ++i)
            {
                const auto& alternative = gmMoves[i];
                if (alternative.is_inexact() || !alternative.previousScoreExact
                    || alternative.score == -VALUE_INFINITE || alternative.pv.empty()
                    || std::abs(alternative.score - gmMoves[0].score) > gmMargin
                    || std::abs(alternative.previousScore) > 2 * gmMargin)
                    continue;
                if (!immediateDraw(alternative.pv[0]))
                {
                    std::swap(gmMoves[0], gmMoves[i]);
                    uciPvSent = false;
                    break;
                }
            }
        }
    }

'''
replace("src/search.cpp",anchor,code+anchor)
print("Pinned source verified; derivative root policy applied.")

replace("src/search.cpp", '    usize multiPV = usize(options["MultiPV"]);\n', '    usize multiPV = std::max(usize(options["MultiPV"]), usize(options["GM Root Lines"]));\n')
