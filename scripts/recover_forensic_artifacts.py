"""Paginated exact artifact recovery. No games are rerun."""
import concurrent.futures,io,json,pathlib,re,subprocess,zipfile
repo="allam775/gm-1000-chess-engine"
def recover(run,pattern,root,expected):
    out=subprocess.check_output(["gh","api","--paginate",f"repos/{repo}/actions/runs/{run}/artifacts?per_page=100","--jq",".artifacts[] | [.id,.name,.expired] | @json"],text=True)
    found={}
    for line in out.splitlines():
        i,n,expired=json.loads(line)
        if re.fullmatch(pattern,n):
            assert not expired and n not in found,n
            found[n]=i
    assert len(found)==expected,(run,len(found),expected)
    def get(pair):
        n,i=pair
        data=subprocess.check_output(["gh","api",f"repos/{repo}/actions/artifacts/{i}/zip"])
        dest=pathlib.Path(root)/n;dest.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert z.testzip() is None
            for member in z.namelist():
                assert (dest/member).resolve().is_relative_to(dest.resolve()),member
            z.extractall(dest)
        return n
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for n in ex.map(get,found.items()):print("verified",n,flush=True)
if __name__=="__main__":
    recover(46573720583,r"world-games-(reckless|plenty|obsidian|berserk|lc0)-\d+","original-world",125)
    recover(46584804707,r"control-games-(reckless|plenty|obsidian|berserk|lc0)-\d+","collected-control",125)
    recover(46596483922,r"personality-\d+","personality-raw",12)
