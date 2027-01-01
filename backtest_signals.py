"""단기 신호 백테스트: 각 신호가 '유리'였던 날 샀다면 20거래일 뒤 수익률이 어땠는지 기간(10·3·1년)과 추세·변동성 조건별로 계산합니다.
사용법: python backtest_signals.py 005930 out.json
"""
import sys, json, datetime as dt
import numpy as np, pandas as pd
from daily_prices import daily_prices
code = sys.argv[1] if len(sys.argv) > 1 else "005930"
out = sys.argv[2] if len(sys.argv) > 2 else f"bt_{code}.json"
H = 20
df = daily_prices(code, (dt.date.today() - dt.timedelta(days=365 * 10 + 200)).isoformat())
df = df[(df["Low"] > 0) & (df["High"] > 0)]  # 거래정지일(0원) 제외
c, h, l, v = df.Close, df.High, df.Low, df.Volume
m20, m60, m120 = c.rolling(20).mean(), c.rolling(60).mean(), c.rolling(120).mean()
sd = c.rolling(20).std(); pb = (c - (m20 - 2 * sd)) / (4 * sd)
d = c.diff(); up = d.clip(lower=0).ewm(alpha=1/14, adjust=False).mean(); dn = (-d.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
rsi = 100 - 100 / (1 + up / dn)
st = (c - l.rolling(14).min()) / (h.rolling(14).max() - l.rolling(14).min()) * 100
rpos = (c - l.rolling(22).min()) / (h.rolling(22).max() - l.rolling(22).min()) * 100
d20 = (c / m20 - 1) * 100
ch5 = c.pct_change(5) * 100; vr = v.rolling(5).mean() / v.rolling(20).mean()
fwd = (c.shift(-H) / c - 1) * 100
uptrend = (c > m120) & (m60 > m120)
sig = {"RSI (14일)": rsi <= 35, "볼린저밴드 위치": pb <= .2, "한 달 가격 범위 위치": rpos <= 25, "스토캐스틱 (14일)": st <= 20,
       "20일 이동평균 대비": d20 <= -5, "5일 주가·거래량": (ch5 > 0) & (vr >= 1)}
score = sum(s.astype(int) for s in sig.values())
sig["유리 신호 3개 이상"] = score >= 3
vol = c.pct_change().rolling(20).std() * np.sqrt(252) * 100
win10 = df.index >= df.index[-1] - pd.Timedelta(days=3650)
thr = float(vol[win10].quantile(.7))
hv = vol >= thr
conds = {"all": pd.Series(True, index=c.index), "up": uptrend, "dn": ~uptrend,
         "up_hv": uptrend & hv, "up_lv": uptrend & ~hv, "dn_hv": ~uptrend & hv, "dn_lv": ~uptrend & ~hv}
def stats(mask):
    r = fwd[mask]
    return {"n": int(len(r)), "avg": round(float(r.mean()), 2) if len(r) else None, "win": round(float((r > 0).mean() * 100), 1) if len(r) else None}
periods = {}
for key, yrs in (("10y", 10), ("3y", 3), ("1y", 1)):
    pw = (df.index >= df.index[-1] - pd.Timedelta(days=int(365 * yrs))) & fwd.notna() & m120.notna()
    periods[key] = {"from": df.index[pw][0].strftime("%Y-%m-%d"), "to": df.index[pw][-1].strftime("%Y-%m-%d"),
                    "base": {ck: stats(cm & pw) for ck, cm in conds.items()},
                    "signals": [{"name": k, **{ck: stats(sm & cm & pw) for ck, cm in conds.items()}} for k, sm in sig.items()]}
res = {"code": code, "horizon": H, "periods": periods,
       "trendNow": {"up": bool(uptrend.iloc[-1]), "c": int(c.iloc[-1]), "m60": round(float(m60.iloc[-1])), "m120": round(float(m120.iloc[-1])),
                    "m120slope": round(float((m120.iloc[-1] / m120.iloc[-21] - 1) * 100), 1)},
       "volNow": {"vol": round(float(vol.iloc[-1]), 1), "pct": round(float((vol[win10] < vol.iloc[-1]).mean() * 100)), "thr": round(thr, 1), "high": bool(hv.iloc[-1]),
                  "median": round(float(vol[win10].median()), 1)}}
json.dump(res, open(out, "w"), ensure_ascii=False, indent=1)
p10 = periods["10y"]; print(json.dumps(res["volNow"]), json.dumps(p10["base"]["dn_hv"]), [(x["name"], x["dn_hv"]) for x in p10["signals"]])
