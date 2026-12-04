"""동종업계 비교: 같은 업종 회사들의 PER·PBR·ROE·시가총액·적정주가(S-RIM) 차이를 모읍니다.
사용법: python fetch_peers.py 005930 out.json [screen.json]
- 업종은 네이버 증권 업종 분류를 써요. 표에는 이 종목 + 네이버가 고른 비교 회사 + 시가총액 큰 회사로 최대 8곳을 넣어요.
- 업종 중간값은 업종 안의 모든 회사(우선주·스팩·리츠·아주 작은 회사 제외)로 계산해요.
  screen.json(저평가 종목 찾기 결과)이 있으면 그 값을 쓰고, 없으면 표에 나온 회사로만 계산해요.
- 적정주가는 screen_value.py 와 똑같은 방법(리포트의 '보수적' S-RIM)이에요.
"""
import sys, json, statistics
from concurrent.futures import ThreadPoolExecutor
from screen_value import get, num, calc, PREF, SKIP, MIN_CAP, R, W

code = sys.argv[1]
out = sys.argv[2] if len(sys.argv) > 2 else f"peers_{code}.json"
screen = {}
if len(sys.argv) > 3:
    try: screen = {r["code"]: r for r in json.load(open(sys.argv[3]))["rows"]}
    except Exception as e: print("screen.json 없음, 표에 나온 회사로만 중간값 계산:", e, file=sys.stderr)
MAX_PEERS = 8

integ = get(f"https://m.stock.naver.com/api/stock/{code}/integration")
ind = integ and integ.get("industryCode")
if not ind: sys.exit(f"{code}: 업종 정보 없음")

members, group, p = [], {}, 1
while True:
    j = get(f"https://m.stock.naver.com/api/stocks/industry/{ind}?page={p}&pageSize=100") or {}
    group = j.get("groupInfo") or group
    s = j.get("stocks") or []
    for x in s:
        name = x["stockName"]
        if x.get("stockEndType") != "stock": continue
        if x["itemCode"] != code and (PREF.search(name) or SKIP.search(name)): continue
        cap = num(x.get("marketValue"))  # 억원
        if x["itemCode"] != code and cap < MIN_CAP: continue
        members.append({"code": x["itemCode"], "name": name, "close": num(x.get("closePrice")), "cap": round(cap)})
    if len(s) < 100: break
    p += 1
members.sort(key=lambda m: -m["cap"])
byCode = {m["code"]: m for m in members}
if code not in byCode: sys.exit(f"{code}: 업종 목록에 없음")

# 표에 넣을 회사: 이 종목 → 네이버 비교 회사 → 시가총액 큰 순
pick = [code] + [x["itemCode"] for x in integ.get("industryCompareInfo") or [] if x["itemCode"] in byCode]
pick += [m["code"] for m in members]
shown = list(dict.fromkeys(pick))[:MAX_PEERS + 1]

def row(m, fresh=False):
    r = None if fresh else screen.get(m["code"])
    if r is None:
        try: r = calc({**m, "mk": ""})
        except Exception: r = None
    base = {"code": m["code"], "name": m["name"], "cap": m["cap"], "close": int(m["close"])}
    if not r: return {**base, "noData": True}
    return {**base, "per": r["per"], "pbr": r["pbr"], "roe": r["roe3"], "roeQ": r["roeQ"], "div": r["div"],
            "fair": r["fair"], "up": r["up"], "loss": r["loss"]}

with ThreadPoolExecutor(6) as ex:  # 표에 나오는 회사는 오늘 값으로 새로 계산
    rows = list(ex.map(lambda c: row(byCode[c], fresh=True), shown))
for r in rows: r["me"] = r["code"] == code

pool = {r["code"]: r for r in rows}
for m in members:
    if m["code"] not in pool and m["code"] in screen: pool[m["code"]] = row(m)
pool = [r for c, r in pool.items() if c != code and not r.get("noData")]

def med(key, positive=False):
    v = [r[key] for r in pool if r.get(key) is not None and (r[key] > 0 if positive else True)]
    return {"v": round(statistics.median(v), 2), "n": len(v)} if len(v) >= 2 else None

def rank(key, reverse=False):  # 업종 안에서 몇 번째인지 (1 = PER·PBR은 가장 낮음, ROE·적정가 차이는 가장 높음)
    me = next(r for r in rows if r["me"])
    ok = lambda x: x is not None and (x > 0 if key in ("per", "pbr") else True)
    if not ok(me.get(key)): return None
    v = [r[key] for r in pool if ok(r.get(key))]
    return {"rank": sum(1 for x in v if (x > me[key] if reverse else x < me[key])) + 1, "of": len(v) + 1}

# 같은 업종으로 묶인 다른 회사가 거의 없으면(예: 담배 업종의 KT&G) 업종 비교가 의미 없어요.
# 그럴 때는 같은 시장(코스피/코스닥) 전체 회사의 중간값과 비교해요. 표에는 이 종목만 나오고, 화면에 이유를 적어요.
scope = "industry"
if len(pool) < 2 and screen:
    mk = (screen.get(code) or {}).get("mk") or next((r.get("mk") for r in screen.values() if r.get("mk")), "")
    pool = [r for c, r in screen.items() if c != code and (not mk or r.get("mk") == mk)
            and not PREF.search(r["name"]) and not SKIP.search(r["name"])]
    pool = [{**r, "roe": r.get("roe3")} for r in pool]
    scope = "market"; scope_name = {"KOSPI": "코스피", "KOSDAQ": "코스닥"}.get(mk, mk or "시장")
    print(f"{code}: 같은 업종 회사가 {len(members) - 1}곳뿐이라 {scope_name} 전체({len(pool)}곳)와 비교해요")

data = {"industry": group.get("name"), "industryCode": ind, "members": len(members), "r": R, "w": W,
        "scope": scope, **({"scopeName": scope_name} if scope == "market" else {}),
        "rows": rows,
        "median": {"per": med("per", True), "pbr": med("pbr", True), "roe": med("roe"), "up": med("up"), "div": med("div")},
        "rank": {"per": rank("per"), "pbr": rank("pbr"), "roe": rank("roe", True), "up": rank("up", True)},
        "pool": len(pool)}
json.dump(data, open(out, "w"), ensure_ascii=False, indent=1, allow_nan=False)
print("saved", out, data["industry"], len(rows), "rows, pool", len(pool))
