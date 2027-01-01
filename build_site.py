"""관심종목 드롭다운 리포트 사이트를 만듭니다.
사용법: python build_site.py 출력폴더 005930 042660 ...
각 종목은 make_report.py와 같은 순서로 데이터를 모은 뒤, 출력폴더/data/<코드>.json 으로 저장하고
출력폴더/index.html 은 드롭다운에서 고른 종목의 데이터를 불러와 그려요.
"""
import sys, os, json, pathlib, subprocess
here = pathlib.Path(__file__).parent
out = pathlib.Path(sys.argv[1]).resolve(); codes = sys.argv[2:]
(out / "data").mkdir(parents=True, exist_ok=True); work = out / "_work"; work.mkdir(exist_ok=True)
run = lambda *a: subprocess.run([sys.executable, *map(str, a)], check=True)
lst = [x for x in (json.load(open(out / "data" / "list.json")) if (out / "data" / "list.json").exists() else []) if x["code"] not in codes] if codes != ["--rebuild"] else []
if codes == ["--rebuild"]:  # 데이터는 그대로 두고 화면(index.html)만 다시 만들기
    codes = []; lst = json.load(open(out / "data" / "list.json"))
for code in codes:
    d, bt, tm, sh = work / f"{code}.json", work / f"bt_{code}.json", work / f"timing_{code}.json", work / f"short_{code}.json"
    try: run(here / "fetch_report_data.py", code, d)
    except Exception as e: print("FAIL", code, e); continue
    data = json.load(open(d))
    for key, script, f in (("bt", "backtest_signals.py", bt), ("timing", "timing_rule.py", tm), ("short", "fetch_short.py", sh), ("flow", "fetch_flow.py", work / f"flow_{code}.json"),
                              ("overview", "fetch_overview.py", work / f"ov_{code}.json")):
        try: run(here / script, code, f); data[key] = json.load(open(f))
        except Exception as e: print("skip", key, code, "(공매도: KRX 로그인 정보 확인)" if key == "short" else "(수급: 네이버 자료 확인)" if key == "flow" else "(회사 개요: 네이버 기업정보 확인)" if key == "overview" else "(데이터 기간 부족 등)")
    try:  # 동종업계 비교 (SCREEN 환경변수에 저평가 종목 계산 결과가 있으면 업종 중간값에 같이 써요)
        pc = work / f"peers_{code}.json"; scr = os.environ.get("SCREEN")
        run(here / "fetch_peers.py", code, pc, *([scr] if scr and os.path.exists(scr) else [])); data["peerCmp"] = json.load(open(pc))
    except Exception as e: print("skip peerCmp", code, "(업종 정보 없음 등)")
    json.dump(data, open(out / "data" / f"{code}.json", "w"), ensure_ascii=False)
    lst.append({"code": code, "name": data["name"], "asOf": data["asOf"], "close": data["close"], "prevClose": data["prevClose"],
                "halt": data.get("halt")})
    print("ok", code, data["name"])
if not lst:  # 빈 목록을 올리면 사이트에서 관심종목이 사라져요. 여기서 멈추면 이전 사이트가 그대로 남아요.
    sys.exit("오류: 종목 자료를 하나도 만들지 못해서 멈춰요 (사이트는 바꾸지 않아요)")
json.dump(lst, open(out / "data" / "list.json", "w"), ensure_ascii=False)
# 주도주와 비교: 관심종목을 업종별로 묶고 업종마다 주도주를 정해요. 새 종목이 들어오면 여기서 자동으로 다시 묶여요.
try:
    if codes: run(here / "fetch_leaders.py", out / "data")  # --rebuild(화면만 다시 만들기) 때는 건너뛰어요
except Exception as e: print("skip leaders (주도주 비교 실패, 리포트는 그대로 올라가요)", e)
# 가격 비교 페이지(compare.html)용: 종목마다 최근 약 4달 치 종가만 모은 작은 파일
prices = {}
for x in lst:
    try: prices[x["code"]] = [[p["d"], p["c"]] for p in json.load(open(out / "data" / f"{x['code']}.json"))["series"][-90:]]
    except Exception as e: print("skip prices", x["code"], e)
json.dump(prices, open(out / "data" / "prices.json", "w"), ensure_ascii=False, separators=(",", ":"))
tpl = (here / "report_template.html").read_text()
tpl = tpl.replace("<title>삼성전자 종목 리포트</title>", "<meta charset=\"utf-8\">\n<title>주식도우미 종목 리포트</title>")
boot = """(async () => {
const LIST = await (await fetch('data/list.json')).json();
const want = (location.hash || '').slice(1), cur = LIST.find(x => x.code === want) || LIST[0];
const sel = document.getElementById('pick');
// 이름은 글자 그대로 넣어요 (HTML로 해석하지 않아서 KT&G 같은 특수문자도 그대로 보여요)
const opt = x => new Option(`${x.name} (${x.code})${x.lead ? ' · 주도주' : ''}${x.halt ? ' · 거래정지' : ''}`, x.code);
// 주도주 비교에서 묶은 업종별로 나눠 보여줘요 (sectors.json 이 없으면 예전처럼 한 줄로)
const SEC = await fetch('data/sectors.json').then(r => r.ok ? r.json() : null).catch(() => null);
if (SEC && SEC.sectors && SEC.sectors.length) {
  const by = new Map(LIST.map(x => [x.code, x])), used = new Set();
  const gs = SEC.sectors.map(s => { const g = document.createElement('optgroup'); g.label = `${s.industry} (${s.members.length})`;
    s.members.forEach(m => { const x = by.get(m.code); if (x && !used.has(x.code)) { used.add(x.code); g.append(opt(x)); } }); return g; }).filter(g => g.children.length);
  const rest = LIST.filter(x => !used.has(x.code));
  if (rest.length) { const g = document.createElement('optgroup'); g.label = '업종 정보 없음'; g.append(...rest.map(opt)); gs.push(g); }
  sel.replaceChildren(...gs);
} else sel.replaceChildren(...LIST.map(opt));
sel.value = cur.code; document.getElementById('pickrow').hidden = false;
const LATEST = LIST.reduce((m, x) => x.asOf > m ? x.asOf : m, '');
document.getElementById('pickinfo').textContent = `관심종목 ${LIST.length}개 · ${cur.asOf} 종가 기준` + (cur.halt ? ' (거래정지 중)' : cur.asOf < LATEST ? ` (다른 종목은 ${LATEST})` : '');
sel.addEventListener('change', () => { location.hash = sel.value; });
window.addEventListener('hashchange', () => location.reload());
document.title = `${cur.name} 종목 리포트`;
const D = await (await fetch(`data/${cur.code}.json`)).json();
D.__latest = LATEST;"""
assert "{\nconst D = __DATA__;" in tpl
tpl = tpl.replace("{\nconst D = __DATA__;", boot, 1)
i = tpl.rindex("}\n</script>"); tpl = tpl[:i] + "})();\n</script>" + tpl[i + len("}\n</script>"):]
if "--standalone" in sys.argv or __import__("os").environ.get("STANDALONE"):
    tpl = "<!doctype html>\n<html lang=\"ko\">\n<head>\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">\n" + tpl.replace("<style>", "<style>\n:root{padding:env(safe-area-inset-top) 0 0}", 1) + "\n</html>\n"
(out / "index.html").write_text(tpl)
print("site:", out)
