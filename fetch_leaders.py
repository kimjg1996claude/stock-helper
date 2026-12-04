"""주도주와 비교: 관심종목을 업종별로 묶고, 업종마다 주도주를 정해 1대1 비교 자료를 만듭니다.
사용법: python fetch_leaders.py site/data
- 업종은 네이버 증권 업종 분류를 써요. 관심종목끼리 같은 업종이면 한 업종으로 묶어요.
- 주도주는 '관심종목 안에서' 시가총액이 가장 큰 회사예요(우선주는 보통주 시가총액으로 따져요).
- 관심종목에 새 종목이 들어오면 매일 빌드 때 다시 묶어요. 기존 업종에 맞으면 그 업종에 들어가고,
  없던 업종이면 새 업종이 생겨요.
- 업종에 관심종목이 하나뿐이면, 업종 전체에서 시가총액 1위 회사와 비교해요(이 종목이 1위면 2위와 비교).
결과: 각 종목 JSON 에 "leader" 를 넣고, 업종 묶음 전체는 sectors.json 으로 저장해요.
"""
import sys, json, math, pathlib, subprocess, tempfile, datetime as dt
from screen_value import get, num, calc, PREF, SKIP, MIN_CAP

here = pathlib.Path(__file__).parent
data_dir = pathlib.Path(sys.argv[1])
LIST = json.load(open(data_dir / "list.json"))
DATA = {x["code"]: json.load(open(data_dir / f"{x['code']}.json")) for x in LIST if (data_dir / f"{x['code']}.json").exists()}
common = lambda c: c[:5] + "0"  # 우선주 코드(005935, 00088K) → 보통주 코드(005930, 000880)
is_pref = lambda name: bool(PREF.search(name or ""))


def cap_text(t):
    """네이버 시가총액 글자("1,122조 4,855억", "3,210억")를 억원 숫자로 바꿔요."""
    import re
    t = str(t or "").replace(",", "")
    jo = re.search(r"([\d.]+)조", t); eok = re.search(r"([\d.]+)억", t)
    v = (float(jo.group(1)) * 10000 if jo else 0) + (float(eok.group(1)) if eok else 0)
    return round(v) if v else None


def r1(v, nd=1):
    return None if v is None or (isinstance(v, float) and not math.isfinite(v)) else round(v, nd)


# 1) 종목마다 업종 찾기
ind_of = {}
for code, d in DATA.items():
    pc = d.get("peerCmp") or {}
    ind = pc.get("industryCode")
    if not ind:
        integ = get(f"https://m.stock.naver.com/api/stock/{code}/integration") or {}
        ind = integ.get("industryCode")
        if not ind and is_pref(d["name"]):  # 우선주는 보통주의 업종을 써요
            ind = (get(f"https://m.stock.naver.com/api/stock/{common(code)}/integration") or {}).get("industryCode")
    if ind: ind_of[code] = str(ind)
    else: print("업종 정보 없음:", code, d["name"])

# 2) 업종마다 상장사 목록(시가총액 순)
industries = {}
for ind in sorted(set(ind_of.values())):
    members, name, p = [], None, 1
    while True:
        j = get(f"https://m.stock.naver.com/api/stocks/industry/{ind}?page={p}&pageSize=100") or {}
        name = (j.get("groupInfo") or {}).get("name") or name
        s = j.get("stocks") or []
        for x in s:
            if x.get("stockEndType") != "stock": continue
            nm = x["stockName"]
            if PREF.search(nm) or SKIP.search(nm): continue
            members.append({"code": x["itemCode"], "name": nm, "close": num(x.get("closePrice")), "cap": round(num(x.get("marketValue")))})
        if len(s) < 100: break
        p += 1
    members.sort(key=lambda m: -m["cap"])
    industries[ind] = {"name": name or "기타", "members": members}


def company_cap(code):
    """회사 시가총액(억원). 우선주는 보통주 시가총액으로 따져요."""
    ind = industries.get(ind_of.get(code), {"members": []})
    for c in (common(code), code):
        m = next((m for m in ind["members"] if m["code"] == c), None)
        if m: return m["cap"]
    pc = next((r for r in (DATA[code].get("peerCmp") or {}).get("rows", []) if r.get("me")), None)
    return pc["cap"] if pc else (cap_text(DATA[code]["info"].get("marketValue")) or 0)


# 3) 비교 카드: 주가 흐름, 가치 지표, 수익성, 수급
def card(d, val, flow):
    A = d["annual"]
    act = [i for i, p in enumerate(A["periods"]) if not p["est"]]
    row = lambda k: [num(v) if v not in (None, "") else math.nan for v in (A["rows"].get(k) or [None] * len(A["periods"]))]
    op, sales, opm, roe, debt = row("영업이익"), row("매출액"), row("영업이익률"), row("ROE"), row("부채비율")
    li = next((i for i in reversed(act) if not math.isnan(op[i])), None)
    pick = lambda arr, i: r1(arr[i]) if i is not None and i < len(arr) and not math.isnan(arr[i]) else None
    growth = None
    if li is not None and li > 0 and not math.isnan(op[li - 1]) and op[li - 1] > 0:
        growth = r1((op[li] / op[li - 1] - 1) * 100)
    sgrowth = None
    if li is not None and li > 0 and not math.isnan(sales[li - 1]) and sales[li - 1] > 0 and not math.isnan(sales[li]):
        sgrowth = r1((sales[li] / sales[li - 1] - 1) * 100)
    sup = None
    rows = (flow or {}).get("rows") or []
    if len(rows) >= 20:
        def net(n, k): return round(sum(r[k] * r["c"] for r in rows[-n:] if r.get(k) is not None) / 1e8)
        sup = {"f20": net(20, "f"), "i20": net(20, "i"), "f60": net(60, "f"), "i60": net(60, "i"),
               "hold": rows[-1].get("h"), "hold60": rows[-60]["h"] if len(rows) >= 60 else rows[0].get("h")}
        # 이 주식(우선주면 우선주)의 시가총액 대비 20일 외국인+기관 순매수 비율. 회사 크기가 달라도 견줄 수 있어요.
        own_cap = cap_text((d.get("info") or {}).get("marketValue"))
        if own_cap: sup["pct20"] = r1((sup["f20"] + sup["i20"]) / own_cap * 100, 2)
    v = val or {}
    return {"code": d["code"], "name": d["name"], "asOf": d["asOf"], "close": d["close"], "pref": is_pref(d["name"]),
            "cap": company_cap(d["code"]) if d["code"] in DATA else v.get("cap"),
            "returns": d["returns"], "series": [[s["d"], s["c"]] for s in d["series"]],
            "per": v.get("per"), "pbr": v.get("pbr"), "roe3": v.get("roe") if "roe" in v else v.get("roe3"), "div": v.get("div"), "up": v.get("up"),
            "loss": v.get("loss"),
            "year": A["periods"][li]["title"][:4] if li is not None else None,
            "opm": pick(opm, li), "roeY": pick(roe, li), "debt": pick(debt, li), "opG": growth, "salesG": sgrowth,
            "flow": sup, "halt": bool(d.get("halt"))}


def own_val(code):
    pc = DATA[code].get("peerCmp") or {}
    r = next((r for r in pc.get("rows", []) if r.get("me")), None)
    if r and not r.get("noData"): return r
    d = DATA[code]
    try: return calc({"code": code, "name": d["name"], "close": d["close"], "cap": company_cap(code), "mk": ""}) or {}
    except Exception: return {}


ext_cache = {}
def ext_card(m):
    """관심종목이 아닌 회사(업종 1위 등)는 리포트와 같은 방법으로 자료를 새로 모아요."""
    if m["code"] in ext_cache: return ext_cache[m["code"]]
    res = None
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        try:
            subprocess.run([sys.executable, here / "fetch_report_data.py", m["code"], t / "d.json"], check=True, capture_output=True)
            d = json.load(open(t / "d.json"))
            try:
                subprocess.run([sys.executable, here / "fetch_flow.py", m["code"], t / "f.json"], check=True, capture_output=True)
                flow = json.load(open(t / "f.json"))
            except Exception: flow = None
            try: v = calc({**m, "mk": ""}) or {}
            except Exception: v = {}
            res = card(d, {**v, "cap": m["cap"], "roe": v.get("roe3")}, flow)
            res["cap"] = m["cap"]; res["outside"] = True
        except Exception as e:
            print("주도주 자료 실패:", m["code"], m["name"], e)
    ext_cache[m["code"]] = res
    return res


# 4) 업종별로 묶고 주도주 정하기
groups = {}
for code in DATA:
    if code in ind_of: groups.setdefault(ind_of[code], []).append(code)

sectors = []
for ind, codes in groups.items():
    info = industries[ind]
    # 주도주는 보통주 가운데 시가총액이 가장 큰 회사예요. 우선주는 가격·거래량이 회사 전체를 대표하지 못해서
    # 업종에 보통주가 하나도 없을 때만 주도주가 돼요(그때는 회사 시가총액으로 따져요).
    codes.sort(key=lambda c: (is_pref(DATA[c]["name"]), -company_cap(c)))
    leader = codes[0]
    companies = list(dict.fromkeys(common(c) for c in codes))
    top = [m for m in info["members"]]
    sectors.append({"industry": info["name"], "industryCode": ind, "leader": leader, "members": [
        {"code": c, "name": DATA[c]["name"], "cap": company_cap(c)} for c in codes],
        "industryTop": [{"code": m["code"], "name": m["name"], "cap": m["cap"]} for m in top[:3]], "industryCount": len(top)})
    for code in codes:
        me_co = common(code)
        other, kind = None, None
        if code != leader and common(leader) != me_co:
            other, kind = leader, "watch"            # 관심종목 안의 주도주와 비교
        elif code != leader:
            other, kind = leader, "common"           # 우선주 → 같은 회사 보통주(관심종목 안 주도주)
        else:
            nxt = next((c for c in codes[1:] if common(c) != me_co), None)
            if nxt: other, kind = nxt, "watch2"      # 이 종목이 주도주 → 관심종목 안 2등과 비교
        card_other = None
        if other:
            card_other = card(DATA[other], own_val(other), DATA[other].get("flow"))
        else:  # 관심종목에 같은 업종 회사가 없어요 → 업종 전체에서 찾기
            outside = [m for m in top if common(m["code"]) != me_co]
            if outside:
                m = outside[0]
                kind = "market1" if m["cap"] > company_cap(code) else "market2"
                card_other = ext_card(m)
                if card_other is None and len(outside) > 1:
                    m = outside[1]; card_other = ext_card(m)
        me = card(DATA[code], own_val(code), DATA[code].get("flow"))
        DATA[code]["leader"] = {
            "industry": info["name"], "industryCode": ind, "kind": kind if card_other else None,
            "leader": leader, "members": [{"code": c, "name": DATA[c]["name"]} for c in codes],
            "industryTop": sectors[-1]["industryTop"], "industryCount": len(top),
            "me": me, "other": card_other}
        print(f"{DATA[code]['name']}: {info['name']} · {kind} → {card_other['name'] if card_other else '비교 대상 없음'}")

for code in DATA:
    if "leader" not in DATA[code]:
        DATA[code]["leader"] = None
    json.dump(DATA[code], open(data_dir / f"{code}.json", "w"), ensure_ascii=False)
sectors.sort(key=lambda s: (-len(s["members"]), -s["members"][0]["cap"]))
kst = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST")
json.dump({"asOf": kst, "sectors": sectors}, open(data_dir / "sectors.json", "w"), ensure_ascii=False, indent=1)
print("업종", len(sectors), "개:", ", ".join(f"{s['industry']}({len(s['members'])})" for s in sectors))
