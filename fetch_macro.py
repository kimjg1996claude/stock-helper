"""거시 영향 탭(macro.html)용 자료를 모아 macro.json 으로 저장합니다.
사용법: python fetch_macro.py macro.json list.json
- ind: 환율·금리·유가·구리·금·천연가스·BDI의 최근 약 3년 치 하루 값 [날짜, 값]과 1주·1달 변화
  (네이버 증권 시장지표. 네이버가 3년 치까지만 줘요. WTI·천연가스는 미국 에너지정보청 현물 가격: eia_prices.py)
  move: 1달 변화가 그 지표의 평소 1달 변화보다 얼마나 큰지 (표준편차 몇 배인지)
- px: 관심종목(list.json)과 코스피의 최근 약 3년 치 종가 [날짜, 값] (네이버 차트)
- sens: 종목 주간 수익률과 지표 주간 변화의 상관계수. 1년·3년, 그대로(raw)와 코스피 영향을 뺀 값(ex)
  한국 증시와 미국 원자재 시장은 마감 시각이 달라서, 하루 단위 대신 주(금요일) 단위로 맞춰요.
리튬·니켈은 네이버가 시세를 주지 않아서 넣지 못했어요.
"""
import sys, json, math, re, datetime as dt, requests
from eia_prices import eia_series

H = {"User-Agent": "Mozilla/5.0"}
MI = "https://m.stock.naver.com/front-api/marketIndex"
KST = dt.timezone(dt.timedelta(hours=9))
# 키, 종류, 네이버 코드, 이름, 짧은 이름, 단위, 금리인지(변화를 %p로)
IND = [
    ("USDKRW", "exchange", "FX_USDKRW", "원/달러 환율", "환율", "원", False),
    ("KR3Y", "bond", "KR3YT=RR", "국고채 3년", "국채3년", "%", True),
    ("US10Y", "bond", "US10YT=RR", "미국 국채 10년", "미국채10년", "%", True),
    ("WTI", "eia", "WTI", "WTI 유가(현물)", "WTI", "달러/배럴", False),
    ("BRENT", "energy", "LCOcv1", "브렌트유", "브렌트", "달러/배럴", False),
    ("COPPER", "metals", "CMCU0", "구리(런던 현물)", "구리", "달러/톤", False),
    ("GOLD", "metals", "M04020000", "국내 금", "금", "원/g", False),
    ("NATGAS", "eia", "NATGAS", "천연가스(현물)", "천연가스", "달러/MMBtu", False),
    ("BDI", "transport", ".BADI", "BDI 건화물선 운임", "BDI", "포인트", False),
]
num = lambda s: float(str(s).replace(",", "")) if s not in (None, "", "-") else None
TODAY = dt.datetime.now(KST).date()
since = (TODAY - dt.timedelta(days=3 * 366 + 7)).isoformat()


def ind_series(cat, code):
    if cat == "eia":
        try: return eia_series(code, since)
        except Exception as e: print("skip series", code, e); return []
    pts, page = {}, 1
    while page <= 20:  # 한 번에 60일 치. 3년이면 13번쯤
        try:
            j = requests.get(f"{MI}/prices", params={"category": cat, "reutersCode": code, "page": page, "pageSize": 60}, headers=H, timeout=10).json()
            rows = j.get("result") if isinstance(j.get("result"), list) else []
        except Exception as e:
            print("skip series", code, page, e); break
        for r in rows:
            d, v = (r.get("localTradedAt") or "")[:10], num(r.get("closePrice"))
            if d >= since and v: pts.setdefault(d, v)  # 최신 줄이 먼저 와요
        if len(rows) < 60 or (rows[-1].get("localTradedAt") or "") < since: break
        page += 1
    return sorted([d, v] for d, v in pts.items())


def stock_series(code):
    """네이버 차트의 일별 종가 약 3년 치 (종목 코드 또는 KOSPI)."""
    t = requests.get("https://fchart.stock.naver.com/sise.nhn", params={"symbol": code, "timeframe": "day", "count": 800, "requestType": 0}, headers=H, timeout=15).text
    out = []
    for m in re.finditer(r'data="(\d{8})\|[^|]*\|[^|]*\|[^|]*\|([\d.]+)\|', t):
        d = f"{m[1][:4]}-{m[1][4:6]}-{m[1][6:]}"; v = float(m[2])
        if d >= since and v > 0: out.append([d, v])
    return out


def at_or_before(S, day):
    """S(정렬된 [날짜, 값])에서 day 이전 마지막 값."""
    lo, hi = 0, len(S)
    while lo < hi:
        mid = (lo + hi) // 2
        if S[mid][0] <= day: lo = mid + 1
        else: hi = mid
    return S[lo - 1][1] if lo else None


def change(S, days, rate):
    """마지막 값과 days일 전 값의 차이. 금리는 %p, 나머지는 %."""
    if len(S) < 2: return None
    last = dt.date.fromisoformat(S[-1][0]); b = at_or_before(S, (last - dt.timedelta(days=days)).isoformat())
    if b is None: return None
    return round(S[-1][1] - b, 3) if rate else round((S[-1][1] / b - 1) * 100, 2)


def move_z(S, rate):
    """지금 1달 변화가 지난 3년 동안의 1달 변화들에 비해 얼마나 큰지 (표준편차 몇 배)."""
    c = change(S, 30, rate)
    if c is None or len(S) < 120: return None
    xs = []
    for i in range(30, len(S), 5):  # 5일 간격으로 1달 변화 표본
        d = dt.date.fromisoformat(S[i][0]); b = at_or_before(S, (d - dt.timedelta(days=30)).isoformat())
        if b: xs.append(S[i][1] - b if rate else (S[i][1] / b - 1) * 100)
    if len(xs) < 20: return None
    m = sum(xs) / len(xs); sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))
    return round(c / sd, 2) if sd else None


def fridays(start, end):
    d = dt.date.fromisoformat(start); d += dt.timedelta(days=(4 - d.weekday()) % 7)
    out = []
    while d.isoformat() <= end: out.append(d.isoformat()); d += dt.timedelta(days=7)
    return out


def weekly_ret(S, weeks, rate):
    """금요일마다 그때까지의 마지막 값으로 주간 변화. 금리는 차이, 나머지는 로그 수익률."""
    last = dt.date.fromisoformat(S[-1][0]) if S else None
    # 늦게 올라오는 지표는 자료가 끝난 뒤의 주를 "변화 없음"으로 세지 않아요
    lv = [at_or_before(S, w) if last and (dt.date.fromisoformat(w) - last).days < 5 else None for w in weeks]
    out = [None]
    for a, b in zip(lv, lv[1:]):
        out.append(None if a is None or b is None or a == b == 0 else (b - a if rate else math.log(b / a)))
    return out


def corr(x, y):
    p = [(a, b) for a, b in zip(x, y) if a is not None and b is not None]
    if len(p) < 20: return None, len(p)
    n = len(p); mx = sum(a for a, _ in p) / n; my = sum(b for _, b in p) / n
    sxy = sum((a - mx) * (b - my) for a, b in p); sxx = sum((a - mx) ** 2 for a, _ in p); syy = sum((b - my) ** 2 for _, b in p)
    return (round(sxy / math.sqrt(sxx * syy), 3) if sxx and syy else None), n


def pval(r, n):
    """상관계수 r 이 '관계 없음'에서 우연히 나올 확률 (양쪽, Fisher 변환 정규 근사)."""
    if r is None or n < 10 or abs(r) >= 1: return None
    return round(math.erfc(abs(math.atanh(r)) * math.sqrt(n - 3) / math.sqrt(2)), 4)


def resid(y, m):
    """y 에서 코스피(m)로 설명되는 부분을 뺀 나머지 (단순 회귀)."""
    p = [(a, b) for a, b in zip(y, m) if a is not None and b is not None]
    if len(p) < 20: return [None] * len(y)
    n = len(p); ma = sum(a for a, _ in p) / n; mb = sum(b for _, b in p) / n
    vb = sum((b - mb) ** 2 for _, b in p); beta = sum((a - ma) * (b - mb) for a, b in p) / vb if vb else 0
    return [None if a is None or b is None else a - ma - beta * (b - mb) for a, b in zip(y, m)]


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "macro.json"
    lst = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else []
    res = {"updatedAt": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "source": "네이버 증권", "ind": {}, "px": {}, "names": {}, "sens": {}}
    for k, cat, code, name, short, unit, rate in IND:
        S = ind_series(cat, code)
        if len(S) < 30: print("skip", k, "(자료 없음)"); continue
        res["ind"][k] = {"name": name, "short": short, "unit": unit, "rate": rate, "price": S[-1][1], "d": S[-1][0],
                         "w1": change(S, 7, rate), "m1": change(S, 30, rate), "y1": change(S, 365, rate), "move": move_z(S, rate),
                         "series": S}
        print("ind", k, S[-1], res["ind"][k]["w1"], res["ind"][k]["m1"], res["ind"][k]["move"], len(S), "일")
    if not res["ind"]: sys.exit("지표 자료를 하나도 못 받았어요")
    for x in [{"code": "KOSPI", "name": "코스피"}] + lst:
        try:
            S = stock_series(x["code"])
            if len(S) >= 30: res["px"][x["code"]] = S; res["names"][x["code"]] = x["name"]
            else: print("skip px", x["code"], "(기록 부족)")
        except Exception as e: print("skip px", x["code"], e)
    # 상관계수: 1년(52주), 3년(전체)
    end = TODAY.isoformat()
    for per, wk in (("1y", 53), ("3y", 160)):
        weeks = fridays((TODAY - dt.timedelta(weeks=wk)).isoformat(), end)
        if weeks[-1] < end: weeks.append(end)  # 이번 주는 오늘까지
        R = {k: weekly_ret(x["series"], weeks, x["rate"]) for k, x in res["ind"].items()}
        mk = weekly_ret(res["px"].get("KOSPI", []), weeks, False)
        raw, ex, n, p, pex, sub = {}, {}, {}, {}, {}, {}
        thirds = [(i * len(weeks) // 3, (i + 1) * len(weeks) // 3) for i in range(3)]  # 3년을 1년씩 셋으로 (기간별 일관성 검증)
        for code, S in res["px"].items():
            r = weekly_ret(S, weeks, False); rr = resid(r, mk)
            raw[code], ex[code], p[code], pex[code], sub[code] = {}, {}, {}, {}, {}
            for k, ir in R.items():
                raw[code][k], n[code] = corr(r, ir); p[code][k] = pval(raw[code][k], n[code])
                if code == "KOSPI": ex[code][k] = pex[code][k] = None
                else:
                    e, ne = corr(rr, resid(ir, mk)); ex[code][k], pex[code][k] = e, pval(e, ne)
                if per == "3y": sub[code][k] = [corr(r[a:b], ir[a:b])[0] for a, b in thirds]
        res["sens"][per] = {"raw": raw, "ex": ex, "p": p, "pex": pex, "n": n, "from": weeks[0]}
        if per == "3y": res["sens"][per]["sub"] = sub; res["sens"][per]["subFrom"] = [weeks[a] for a, _ in thirds]
    res["order"] = [x["code"] for x in lst if x["code"] in res["px"]]  # 관심종목 순서 (JSON 키는 숫자 코드 순으로 섞일 수 있어서)
    json.dump(res, open(out, "w"), ensure_ascii=False, separators=(",", ":"))
    print("saved", out, len(res["ind"]), "지표", len(res["px"]) - 1, "종목")
