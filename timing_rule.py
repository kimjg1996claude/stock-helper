"""차트만으로 매수·매도 타이밍: 최근 3개월(63거래일) 가격·거래량만 사용합니다.
규칙
  매물대(POC): 최근 63일 동안 거래량이 가장 많이 쌓인 가격대
  매수: (1) 종가가 매물대 위로 올라서거나 (2) 직전 63일 최고 종가를 넘을 때, 그날 거래량이 20일 평균의 1.5배 이상
  매도: 종가가 '보유 중 최고 종가 - 3×ATR'(추적 손절) 또는 '매수가 - 2×ATR'(초기 손절) 아래로 내려갈 때
사용법: python timing_rule.py 005930 out.json
"""
import sys, json, datetime as dt
import numpy as np, pandas as pd
from daily_prices import daily_prices
code = sys.argv[1] if len(sys.argv) > 1 else "005930"
out = sys.argv[2] if len(sys.argv) > 2 else f"timing_{code}.json"
N, BINS, VK = 63, 24, 1.5
df = daily_prices(code, (dt.date.today() - dt.timedelta(days=365 * 10 + 200)).isoformat())
df = df[(df["Low"] > 0) & (df["High"] > 0)]  # 거래정지일(0원) 제외
c, h, l, v = df.Close.astype(float), df.High.astype(float), df.Low.astype(float), df.Volume.astype(float)
tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
atr = tr.rolling(14).mean(); v20 = v.rolling(20).mean()

def profile(i):
    """i일 이전 63일의 매물대: (구간 경계, 구간별 거래량, POC 하단, POC 상단)"""
    s = slice(i - N, i)
    lo, hi = l.iloc[s].min(), h.iloc[s].max()
    edges = np.linspace(lo, hi, BINS + 1)
    typ = ((h + l + c) / 3).iloc[s].values
    vol, _ = np.histogram(typ, bins=edges, weights=v.iloc[s].values)
    k = int(vol.argmax())
    return edges, vol, edges[k], edges[k + 1]

n = len(df); poc_hi = np.full(n, np.nan); hh = c.shift(1).rolling(N).max().values
for i in range(N, n):
    poc_hi[i] = profile(i)[3]
buy = np.zeros(n, bool)
cv, vv, v20v = c.values, v.values, v20.values
for i in range(N + 1, n):
    volok = vv[i] >= VK * v20v[i]
    cross = cv[i - 1] <= poc_hi[i] < cv[i]
    brk = cv[i] > hh[i]
    buy[i] = volok and (cross or brk)

def backtest(start):
    trades, pos, eq, peak_eq, mdd = [], None, 1.0, 1.0, 0.0
    idx = df.index
    for i in range(n):
        if idx[i] < start: continue
        if pos is None and buy[i]:
            pos = {"i": i, "px": cv[i], "top": cv[i], "stop0": cv[i] - 2 * atr.iloc[i]}
        elif pos is not None:
            pos["top"] = max(pos["top"], cv[i])
            stop = max(pos["stop0"], pos["top"] - 3 * atr.iloc[i])
            if cv[i] < stop or i == n - 1:
                r = cv[i] / pos["px"] - 1
                trades.append({"in": idx[pos["i"]].strftime("%Y-%m-%d"), "inPx": int(pos["px"]), "out": idx[i].strftime("%Y-%m-%d"),
                               "outPx": int(cv[i]), "ret": round(r * 100, 1), "days": int(i - pos["i"]), "open": bool(i == n - 1 and cv[i] >= stop)})
                eq *= 1 + r - 0.0025  # 왕복 수수료·세금 약 0.25%
                peak_eq = max(peak_eq, eq); mdd = min(mdd, eq / peak_eq - 1)
                pos = None
    s0 = df.index[df.index >= start][0]
    bh = cv[-1] / c[s0] - 1
    bh_mdd = float((c[s0:] / c[s0:].cummax() - 1).min())
    rets = [t["ret"] for t in trades]
    invested = sum(t["days"] for t in trades) / max(1, (df.index >= start).sum())
    return {"from": s0.strftime("%Y-%m-%d"), "trades": len(trades), "win": round(np.mean([r > 0 for r in rets]) * 100, 1) if rets else None,
            "avgWin": round(np.mean([r for r in rets if r > 0]), 1) if any(r > 0 for r in rets) else None,
            "avgLoss": round(np.mean([r for r in rets if r <= 0]), 1) if any(r <= 0 for r in rets) else None,
            "total": round((eq - 1) * 100, 1), "mdd": round(mdd * 100, 1), "bh": round(bh * 100, 1), "bhMdd": round(bh_mdd * 100, 1),
            "inMarket": round(invested * 100), "list": trades}

end = df.index[-1]
bt = {k: backtest(end - pd.Timedelta(days=int(365 * y))) for k, y in (("10y", 10), ("3y", 3), ("1y", 1))}
edges, vol, plo, phi = profile(n)  # 오늘까지 포함한 최근 63일
price = cv[-1]; a = float(atr.iloc[-1])
above = [(vol[k], edges[k], edges[k + 1]) for k in range(BINS) if edges[k] > price]
below = [(vol[k], edges[k], edges[k + 1]) for k in range(BINS) if edges[k + 1] < price]
res_zone = max(above)[1:] if above else None
sup_zone = max(below)[1:] if below else None
hi63 = float(c.iloc[-N:].max())
trigger = phi if price < phi else hi63
last_buy = df.index[np.where(buy)[0][-1]].strftime("%Y-%m-%d") if buy.any() else None
open_tr = bt["1y"]["list"][-1] if bt["1y"]["list"] and bt["1y"]["list"][-1]["open"] else None
recent = df.iloc[-N:]
data = {"code": code, "asOf": end.strftime("%Y-%m-%d"), "price": int(price), "atr": round(a), "vRatio": round(float(vv[-1] / v20v[-1]), 2),
        "v20": round(float(v20v[-1])), "poc": [round(plo), round(phi)], "hi63": round(hi63), "lo63": round(float(c.iloc[-N:].min())),
        "resistance": [round(x) for x in res_zone] if res_zone else None, "support": [round(x) for x in sup_zone] if sup_zone else None,
        "trigger": round(trigger), "triggerType": "poc" if price < phi else "high", "buyToday": bool(buy[-1]), "lastBuy": last_buy,
        "holding": open_tr, "stopIfBought": round(price - 2 * a),
        "profile": [{"lo": round(edges[k]), "hi": round(edges[k + 1]), "v": int(vol[k])} for k in range(BINS)],
        "bars": [{"d": i.strftime("%Y-%m-%d"), "c": int(r.Close), "v": int(r.Volume), "buy": bool(buy[df.index.get_loc(i)])} for i, r in recent.iterrows()],
        "bt": bt}
json.dump(data, open(out, "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: data[k] for k in ("price", "atr", "vRatio", "poc", "hi63", "lo63", "resistance", "support", "trigger", "triggerType", "buyToday", "lastBuy", "holding", "stopIfBought")}, ensure_ascii=False))
for k, b in bt.items(): print(k, {x: b[x] for x in b if x != "list"})
print(bt["1y"]["list"])
