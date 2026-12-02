"""Exact-cache optimization and opt-in guarded residual over the verified integrated source."""
import pathlib,sys
r=pathlib.Path(sys.argv[1])/"src"
def patch(f,a,b):
    p=r/f;s=p.read_text();assert s.count(a)==1,(f,a,s.count(a));p.write_text(s.replace(a,b))
patch("gm_residual.h","inline float correction(const Position& p,int baseCp) {","inline float correction_uncached(const Position& p,int baseCp) {")
patch("gm_residual.h","inline bool enabled(const Position& p,int mode) {", """// Cache only the raw network output, independent of strength and guard settings.
struct CacheEntry {
    Key key=0;
    int rule50=0, cp=0;
    float result=0;
    bool valid=false;
};
inline thread_local std::array<CacheEntry,8192> resultCache{};
inline float correction(const Position& p,int baseCp) {
    Key k=p.key();
    auto& e=resultCache[(k ^ (uint64_t(uint32_t(baseCp))*0x9e3779b97f4a7c15ULL)) & 8191];
    int r=p.rule50_count();
    if(e.valid && e.key==k && e.rule50==r && e.cp==baseCp) return e.result;
    float result=correction_uncached(p,baseCp);
    e={k,r,baseCp,result,true};
    return result;
}
inline float phase_weight(const Position& p,int mode) {
    if(!mode || p.is_chess960())return 0.0f;
    int n=p.count<ALL_PIECES>();
    if(mode==1)return std::clamp((14.0f-n)/6.0f,0.0f,1.0f);
    if(mode==2)return std::clamp((30.0f-n)/8.0f,0.0f,1.0f);
    return 1.0f;
}
inline float guarded_delta(const Position& p,int cp,float phase,int strength) {
    float confidence=std::clamp((800.0f-std::abs(cp))/500.0f,0.0f,1.0f);
    float rule50=std::clamp((100.0f-p.rule50_count())/40.0f,0.0f,1.0f);
    if(confidence==0 || rule50==0 || phase==0)return 0;
    float raw=correction(p,cp)*strength/100.0f;
    return std::clamp(raw,-30.0f,30.0f)*phase*confidence*rule50;
}
inline bool enabled(const Position& p,int mode) {""")
patch("uci.h","    static int         gm_from_cp(double cp, const Position& pos);","    static int         gm_from_cp(double cp, const Position& pos);\n    static double      gm_cp_scale(const Position& pos);")
patch("uci.cpp","int UCIEngine::gm_from_cp(double cp, const Position& pos) {","double UCIEngine::gm_cp_scale(const Position& pos) {\n    return win_rate_params(pos).a;\n}\n\nint UCIEngine::gm_from_cp(double cp, const Position& pos) {")
patch("evaluate.h","int gmStrength = 100);","int gmStrength = 100, int gmGuard = 0);")
patch("evaluate.cpp","int gmStrength) {","int gmStrength, int gmGuard) {")
patch("evaluate.cpp","    if (gmStrength && GMResidual::enabled(pos, gmMode))","    const float gmPhase = gmGuard && gmStrength ? GMResidual::phase_weight(pos, gmMode) : 0.0f;\n    if (gmStrength && (gmGuard ? gmPhase > 0 : GMResidual::enabled(pos, gmMode)))")
patch("evaluate.cpp","        int cp = UCIEngine::to_cp(Value(zero), pos);","        double scale = UCIEngine::gm_cp_scale(pos);\n        int cp = int(std::round(100 * zero / scale));")
patch("evaluate.cpp","            float delta = GMResidual::correction(pos, cp) * gmStrength / 100.0f;\n            v += UCIEngine::gm_from_cp(delta, pos);","            float delta = gmGuard ? GMResidual::guarded_delta(pos, cp, gmPhase, gmStrength)\n                                  : GMResidual::correction(pos, cp) * gmStrength / 100.0f;\n            v += int(std::round(double(delta) * scale / 100.0));")
patch("search.cpp",'int(options["GM Neural Strength"]));','int(options["GM Neural Strength"]), int(options["GM Neural Guard"]));')
patch("engine.cpp",'    options.add("GM Neural Strength", Option(50, 0, 100, [this](const Option&) {','    options.add("GM Neural Guard", Option(0, 0, 1, [this](const Option&) {\n        search_clear(); return std::nullopt;\n    }));\n    options.add("GM Neural Strength", Option(50, 0, 100, [this](const Option&) {')
print("Added exact residual cache, shared cp scale and optional smooth guarded policy; old behavior retained with guard off.")
