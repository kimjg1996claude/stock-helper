"""저평가 종목 찾기: 코스피·코스닥 전 종목의 적정주가(S-RIM)를 계산해 JSON으로 저장합니다.
사용법: python screen_value.py site/data/screen.json
적정주가는 종목 리포트의 "기업가치" 섹션 '보수적' 값과 같은 방법이에요.
  1주당 순자산(최근 분기 실적) + 순자산 × (과거 3년 평균 ROE − 요구수익률 8%) × 0.9 / (1 + 8% − 0.9)
데이터: 네이버 증권. 우선주·스팩·리츠·ETF와 시가총액이 아주 작은 종목은 미리 뺍니다.
"""
import sys, re, json, math, time, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import requests

H = {"User-Agent": "Mozilla/5.0"}
R, W = 8, 0.9            # 요구수익률(%)과 초과이익 유지 정도 (리포트와 같은 값)
MIN_CAP = 300            # 억원, 이보다 작은 종목은 계산하지 않아요
ses = requests.Session(); ses.headers.update(H)

def get(u, tries=3):
    for i in range(tries):
        try:
            r = ses.get(u, timeout=15)
            if r.status_code == 200: return r.json()
        except Exception: pass
        time.sleep(1 + i * 2)
    return None

def num(x):  # 리포트의 num() 과 같은 규칙: 숫자만 남기고, 비면 0, 이상하면 NaN
    s = re.sub(r"[^0-9.\-]", "", str(x))
    if s == "" or x is None: return 0.0
    try: return float(s)
    except ValueError: return math.nan

def fin(code, kind):
    j = get(f"https://m.stock.naver.com/api/stock/{code}/finance/{kind}")
    f = j and j.get("financeInfo")
    if not f: return None
    cols = [(t["key"], t["title"], t["isConsensus"] == "Y") for t in f["trTitleList"]]
    rows = {r["title"]: [num(r["columns"].get(k, {}).get("value")) for k, _, _ in cols] for r in f["rowList"]}
    return {"periods": [{"title": t, "est": e} for _, t, e in cols], "rows": rows}

PREF = re.compile(r"\d?우[A-Z]?$|우\(전환\)$")
SKIP = re.compile(r"스팩|리츠|REIT|기업인수목적", re.I)

def calc(s):
    code, close = s["code"], s["close"]
    A, q = fin(code, "annual"), fin(code, "quarter")
    if not A or not q or close <= 0: return None
    qb = q["rows"].get("BPS") or []
    bi = [i for i, v in enumerate(qb) if not q["periods"][i]["est"] and v and not math.isnan(v)]
    if not bi: return None
    bi = bi[-1]; B = qb[bi]
    Ar = A["rows"].get("ROE") or []
    act = [v for i, v in enumerate(Ar) if not A["periods"][i]["est"] and not math.isnan(v)]
    if not act or B <= 0: return None
    avg3 = sum(act[-3:]) / min(3, len(act))
    fair = B + B * (avg3 / 100 - R / 100) * W / (1 + R / 100 - W)
    # 참고 지표
    ai = [i for i, p in enumerate(A["periods"]) if not p["est"]]
    last = ai[-1] if ai else None
    pick = lambda row: (A["rows"].get(row) or [math.nan] * len(A["periods"]))[last] if last is not None else math.nan
    eps, dps, ni = pick("EPS"), pick("주당배당금"), pick("당기순이익")
    est = next((i for i, p in enumerate(A["periods"]) if p["est"]), None)
    qR = q["rows"].get("ROE") or []; qE = q["rows"].get("EPS") or []
    qroe = [(v if not math.isnan(v) else (qE[i] * 4 / qb[i] * 100 if i < len(qE) and qE[i] and qb[i] and qb[i] > 0 and not q["periods"][i]["est"] else math.nan))
            for i, v in enumerate(qR)]
    qroe = [v for v in qroe if not math.isnan(v)]
    r1 = lambda v, nd=1: None if v is None or (isinstance(v, float) and not math.isfinite(v)) else round(v, nd)
    return {**s, "close": int(close), "bps": round(B), "bpsAt": q["periods"][bi]["title"].rstrip("."),
            "roe3": r1(avg3), "roeN": len(act[-3:]), "roeMin": r1(min(act[-3:])), "roeQ": r1(qroe[-1]) if qroe else None,
            "roeE": r1(Ar[est]) if est is not None and not math.isnan(Ar[est]) else None,
            "fair": round(fair), "up": r1((fair / close - 1) * 100),
            "per": r1(close / eps) if eps and eps > 0 else None, "pbr": r1(close / B, 2),
            "div": r1(dps / close * 100) if dps and dps > 0 else 0, "loss": bool(ni < 0 or eps < 0) if last is not None else None}

def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "screen.json"
    # 1) 전 종목 목록 (시가총액 순)
    stocks = []
    for mk in ("KOSPI", "KOSDAQ"):
        p = 1
        while True:
            j = get(f"https://m.stock.naver.com/api/stocks/marketValue/{mk}?page={p}&pageSize=100")
            s = (j or {}).get("stocks") or []
            for x in s:
                if x.get("stockEndType") != "stock": continue
                name = x["stockName"]
                if PREF.search(name) or SKIP.search(name): continue
                cap = num(x.get("marketValueRaw")) / 1e8
                if cap < MIN_CAP: continue
                if (x.get("tradeStopType") or {}).get("name") not in (None, "TRADING"): continue
                stocks.append({"code": x["itemCode"], "name": name, "mk": mk, "close": num(x["closePriceRaw"]), "cap": round(cap)})
            if len(s) < 100: break
            p += 1
    print("종목 수:", len(stocks), file=sys.stderr)

    t0 = time.time()
    with ThreadPoolExecutor(8) as ex:
        rows = [r for r in ex.map(calc, stocks) if r]
    rows.sort(key=lambda r: -r["up"])
    kst = dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    json.dump({"asOf": kst.strftime("%Y-%m-%d %H:%M KST"), "r": R, "w": W, "minCap": MIN_CAP, "rows": rows},
              open(out, "w"), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    print(f"saved {out}: {len(rows)}개 ({time.time() - t0:.0f}초)", file=sys.stderr)

if __name__ == "__main__":
    main()
