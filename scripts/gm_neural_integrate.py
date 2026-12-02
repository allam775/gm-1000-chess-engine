"""Export the exact frozen residual weights and patch only the evaluation boundary."""
import argparse,hashlib,json,pathlib,numpy as np
def main(root,weights,cpp):
    r=pathlib.Path(root)/"src";w=pathlib.Path(weights);a=np.load(w,allow_pickle=False)
    assert a["embedding_int16"].shape==(6145,64) and a["embedding_int16"].dtype==np.int16 and int(a["scale"])==256
    assert a["bias"].shape==(64,) and a["head.0.weight"].shape==(32,136) and a["head.0.bias"].shape==(32,) and a["head.2.weight"].shape==(1,32) and a["head.2.bias"].shape==(1,)
    assert not a["embedding_int16"][0].any()
    def num(x):
        s=format(float(x),".9g")
        if "." not in s and "e" not in s:s+=".0"
        return s+"f"
    def row(xs,integer=False):return "{"+",".join(str(int(x)) if integer else num(x) for x in xs)+"}"
    out=["// Original trained GM residual weights, GPL-3.0-or-later.\n#pragma once\n#include <cstdint>\nnamespace Stockfish::GMResidual::Weights {",
    "alignas(32) inline constexpr int16_t embedding[6145][64]={"+",\n".join(row(x,True) for x in a["embedding_int16"])+"};",
    "inline constexpr float bias[64]="+row(a["bias"])+";",
    "inline constexpr float head0[32][136]={"+",\n".join(row(x) for x in a["head.0.weight"])+"};",
    "inline constexpr float head0bias[32]="+row(a["head.0.bias"])+";",
    "inline constexpr float head2[32]="+row(a["head.2.weight"][0])+";",
    "inline constexpr float head2bias[1]="+row(a["head.2.bias"])+";","}"]
    (r/"gm_residual_weights.h").write_text("\n".join(out)+"\n")
    (r/"gm_residual.h").write_text(pathlib.Path(cpp).read_text())
    def patch(f,old,new):
        p=r/f;s=p.read_text();assert s.count(old)==1,(f,old,s.count(old));p.write_text(s.replace(old,new))
    patch("evaluate.h","int                            optimism);","int                            optimism, int gmMode = 0, int gmStrength = 100);")
    patch("evaluate.cpp",'#include "evaluate.h"','#include "evaluate.h"\n#include "gm_residual.h"')
    patch("evaluate.cpp","int                            optimism) {","int                            optimism, int gmMode, int gmStrength) {")
    patch("evaluate.cpp","    // Guarantee evaluation does not hit the tablebase range","""    // Match the zero-optimism static target used in training, in UCI cp units.
    if (gmStrength && GMResidual::enabled(pos, gmMode))
    {
        int zero = nnue + nnue * i64(material) / 91000;
        zero -= zero * pos.rule50_count() / 199;
        zero = std::clamp(zero, VALUE_TB_LOSS_IN_MAX_PLY + 1, VALUE_TB_WIN_IN_MAX_PLY - 1);
        int cp = UCIEngine::to_cp(Value(zero), pos);
        if (std::abs(cp) <= 1500)
        {
            float delta = GMResidual::correction(pos, cp) * gmStrength / 100.0f;
            v += UCIEngine::gm_from_cp(delta, pos);
        }
    }

    // Guarantee evaluation does not hit the tablebase range""")
    patch("evaluate.cpp",'    ss << " [with scaled NNUE, ...]\\n";','''    ss << " [with scaled NNUE, ...]\\n";
    int gmBase = UCIEngine::to_cp(pos.side_to_move() == WHITE ? v : -v, pos);
    ss << "GM residual base " << gmBase << " delta " << std::setprecision(6)
       << GMResidual::correction(pos, gmBase) << "\\n";''')
    patch("uci.h","    static int         to_cp(Value v, const Position& pos);","    static int         to_cp(Value v, const Position& pos);\n    static int         gm_from_cp(double cp, const Position& pos);")
    patch("uci.cpp","std::string UCIEngine::wdl(Value v, const Position& pos) {","""int UCIEngine::gm_from_cp(double cp, const Position& pos) {
    auto [a,b] = win_rate_params(pos);
    return int(std::round(cp * a / 100.0));
}

std::string UCIEngine::wdl(Value v, const Position& pos) {""")
    patch("search.cpp","optimism[pos.side_to_move()]);","optimism[pos.side_to_move()], int(options[\"GM Neural Mode\"]),\n                          int(options[\"GM Neural Strength\"]));")
    patch("engine.cpp",'    options.add("GM Clock Search", Option(0, 0, 1));','''    options.add("GM Clock Search", Option(0, 0, 1));
    options.add("GM Neural Mode", Option(0, 0, 3, [this](const Option&) {
        search_clear(); return std::nullopt;
    }));
    options.add("GM Neural Strength", Option(50, 0, 100, [this](const Option&) {
        search_clear(); return std::nullopt;
    }));''')
    manifest={"weights_sha256":hashlib.sha256(w.read_bytes()).hexdigest(),"schema":"king-bucket-v1","mode":{"0":"off","1":"<=10 pieces","2":"<=28 pieces","3":"all"},"strength_default":50,"default_mode":0}
    pathlib.Path("build/neural-integration-manifest.json").write_text(json.dumps(manifest,indent=2))
    print(json.dumps(manifest,indent=2))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("root");p.add_argument("weights");p.add_argument("cpp");a=p.parse_args();main(a.root,a.weights,a.cpp)
