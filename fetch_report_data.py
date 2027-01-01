"""주식도우미: 종목 하나의 리포트 데이터를 모아 JSON으로 저장합니다.
사용법: python fetch_report_data.py 005930 out.json
데이터: 네이버 증권(시세·지표·수급·공시·뉴스·리서치), daily_prices.py(네이버 일별 시세)
"""
import sys, json, html, datetime as dt
import requests, pandas as pd
from daily_prices import daily_prices

code = sys.argv[1] if len(sys.argv) > 1 else "005930"
out = sys.argv[2] if len(sys.argv) > 2 else f"{code}.json"
API = f"https://m.stock.naver.com/api/stock/{code}"
H = {"User-Agent": "Mozilla/5.0"}
import math
nz = lambda x, nd=0: None if x is None or not math.isfinite(float(x)) else (round(float(x), nd) if nd else round(float(x)))
get = lambda u: requests.get(u, headers=H, timeout=15).json()

integ = get(API + "/integration")
start = (dt.date.today() - dt.timedelta(days=400)).isoformat()
raw = daily_prices(code, start)
df = raw[(raw["Low"] > 0) & (raw["High"] > 0)]  # 거래정지일(0원) 제외
c = df["Close"]
ma = {n: c.rolling(n).mean() for n in (20, 60, 120)}
d = c.diff(); up = d.clip(lower=0).ewm(alpha=1/14, adjust=False).mean(); dn = (-d.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
rsi = 100 - 100 / (1 + up / dn)
last = df.index[-1]
def ret(days):
    base = c[c.index <= last - dt.timedelta(days=days)]
    return round((c.iloc[-1] / base.iloc[-1] - 1) * 100, 1) if len(base) else None
yr = df[df.index > last - dt.timedelta(days=365)]

def fin(kind):
    f = get(f"{API}/finance/{kind}")["financeInfo"]
    cols = [(t["key"], t["title"], t["isConsensus"] == "Y") for t in f["trTitleList"]]
    rows = {r["title"]: [r["columns"].get(k, {}).get("value") for k, _, _ in cols] for r in f["rowList"]}
    return {"periods": [{"title": t, "est": e} for _, t, e in cols], "rows": rows}

news = []
for g in get(f"https://m.stock.naver.com/api/news/stock/{code}?pageSize=8&page=1"):
    for it in g["items"][:1]:
        news.append({"title": html.unescape(it["titleFull"]), "office": it["officeName"], "dt": it["datetime"], "url": it["mobileNewsUrl"]})

data = {
    "code": code, "name": integ["stockName"], "asOf": last.strftime("%Y-%m-%d"),
    "fetchedAt": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST"),
    "close": int(c.iloc[-1]), "prevClose": int(c.iloc[-2]),
    "info": {i["code"]: i["value"] for i in integ["totalInfos"]},
    "returns": {"1M": ret(30), "3M": ret(91), "6M": ret(182), "1Y": ret(365)},
    "ma": {str(n): nz(s.iloc[-1]) for n, s in ma.items()},
    "rsi": nz(rsi.iloc[-1], 1),
    "series": [{"d": i.strftime("%Y-%m-%d"), "o": int(r.Open), "h": int(r.High), "l": int(r.Low), "c": int(r.Close), "v": int(r.Volume),
                "m20": None if ma[20][i] != ma[20][i] else round(float(ma[20][i])),
                "m60": None if ma[60][i] != ma[60][i] else round(float(ma[60][i]))} for i, r in yr.iterrows()],
    "flows": [{"d": f["bizdate"], "frgn": f["foreignerPureBuyQuant"], "inst": f["organPureBuyQuant"],
               "indiv": f["individualPureBuyQuant"], "hold": f["foreignerHoldRatio"]} for f in integ["dealTrendInfos"]],
    "consensus": integ.get("consensusInfo"),
    "research": [{"broker": r["bnm"], "title": r["tit"], "date": r["wdt"]} for r in integ.get("researches", [])],
    "annual": fin("annual"), "quarter": fin("quarter"),
    "disclosures": [{"title": x["title"], "dt": x["datetime"]} for x in get(API + "/disclosure")[:6]],
    "news": news[:6],
}
sd20 = c.rolling(20).std(); v20 = df["Volume"].rolling(20).mean()
lo14 = df["Low"].rolling(14).min(); hi14 = df["High"].rolling(14).max(); stoch = (c - lo14) / (hi14 - lo14) * 100
tr = pd.concat([df["High"] - df["Low"], (df["High"] - c.shift()).abs(), (df["Low"] - c.shift()).abs()], axis=1).max(axis=1)
data["atr"] = nz(tr.rolling(14).mean().iloc[-1])
rec = df.tail(30)
data["recent"] = [{"d": i.strftime("%Y-%m-%d"), "o": int(r.Open), "h": int(r.High), "l": int(r.Low), "c": int(r.Close), "v": int(r.Volume),
                   "m20": nz(ma[20][i]), "bu": nz(ma[20][i] + 2 * sd20[i]), "bl": nz(ma[20][i] - 2 * sd20[i]),
                   "rsi": nz(rsi[i], 1), "v20": nz(v20[i]), "st": nz(stoch[i], 1)} for i, r in rec.iterrows()]
peers = []
for pc in integ.get("industryCompareInfo", [])[:4]:
    pi = {x["code"]: x["value"] for x in get(f"https://m.stock.naver.com/api/stock/{pc['itemCode']}/integration")["totalInfos"]}
    peers.append({"code": pc["itemCode"], "name": pc["stockName"], "per": pi.get("per"), "cnsPer": pi.get("cnsPer"), "pbr": pi.get("pbr"), "div": pi.get("dividendYieldRatio")})
data["peers"] = peers

# 거래정지 감지: 네이버의 거래 상태가 '정지'이거나, 마지막 거래일 뒤로 거래 없는 날(시가·거래량 0)만 이어지면 정지로 봐요.
# 이렇게 하면 리포트·가격 비교가 멈춘 가격을 '오늘 가격'처럼 보여주지 않아요.
halt = None
try:
    b = get(API + "/basic")
    stop = (b.get("tradeStopType") or {}).get("name") not in (None, "TRADING") or b.get("tradableStatus") == "halt"
    stop_txt = ((b.get("tradeStopType") or {}).get("text") or "").split(".")[0]
    base_px = b.get("closePrice")
except Exception:
    stop, stop_txt, base_px = False, "", None
tail = raw[raw.index > last]
if stop or (len(tail) and (tail["Volume"] == 0).all()):
    halt = {"since": tail.index[0].strftime("%Y-%m-%d") if len(tail) else None,  # 거래가 멈춘 첫날
            "lastTraded": data["asOf"], "lastClose": data["close"],
            "basePrice": int(str(base_px).replace(",", "")) if base_px and str(base_px).replace(",", "").isdigit() else None,
            "checkedAt": data["fetchedAt"][:10], "byNaver": bool(stop), "text": stop_txt or "거래정지"}
data["halt"] = halt
json.dump(data, open(out, "w"), ensure_ascii=False, indent=1, allow_nan=False)
print("saved", out, len(data["series"]), "days")
