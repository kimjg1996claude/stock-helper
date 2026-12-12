"""선물 수급 신호(코스피200 선물 베이시스, 외국인 선물 순매수, 만기일, 밤사이 반도체)를 모아 futures.json 으로 저장합니다.
사용법: python fetch_futures.py futures.json [list.json]
- 코스피200 선물·코스피200 지수 하루 종가: 네이버 증권 (m.stock.naver.com/api/index/FUT, KPI200)
- 투자자별(외국인·기관·개인) 코스피200 선물 순매수: 네이버 증권 (m.stock.naver.com/api/index/FUT/trend, 단위 계약)
- 필라델피아 반도체지수·마이크론: 네이버 증권 해외 (api.stock.naver.com)
- 만기일: 매월 둘째 목요일 (휴장일이면 그 전 거래일). 3·6·9·12월은 선물·옵션 동시 만기
list.json 을 주면 관심종목마다 '외국인 선물 순매수 다음 날 이 종목이 오른 비율'을 계산해요 (data/<코드>.json 의 종가를 써요).
개별주식선물(삼성전자 선물 등)과 미결제약정, 야간 선물은 한국거래소 로그인이 필요하거나 무료 자료가 없어서 빠져 있어요.
"""
import sys, json, pathlib, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import requests

H = {"User-Agent": "Mozilla/5.0"}
KST = dt.timezone(dt.timedelta(hours=9))
M = "https://m.stock.naver.com/api/index"
FLOW_DAYS = 250  # 외국인 선물 순매수를 모을 거래일 수 (약 1년)
num = lambda s: float(str(s).replace(",", "").replace("+", "")) if s not in (None, "", "-") else None
today = dt.datetime.now(KST).date()


def daily(code, pages=5):
    """하루 종가 [날짜, 값] 최근 약 1년 (한 번에 60일)."""
    pts = {}
    for page in range(1, pages + 1):
        rows = requests.get(f"{M}/{code}/price", params={"page": page, "pageSize": 60}, headers=H, timeout=10).json()
        for r in rows if isinstance(rows, list) else []:
            d, v = (r.get("localTradedAt") or "")[:10], num(r.get("closePrice"))
            if d and v: pts.setdefault(d, v)
        if not isinstance(rows, list) or len(rows) < 60: break
    return sorted(pts.items())


def flow(day):
    """그날 투자자별 코스피200 선물 순매수 (계약)."""
    try:
        r = requests.get(f"{M}/FUT/trend", params={"bizdate": day.replace("-", "")}, headers=H, timeout=10).json()
        if r.get("bizdate") != day.replace("-", ""): return None
        f, p, i = num(r.get("foreignValue")), num(r.get("personalValue")), num(r.get("institutionalValue"))
        if f is None or (f == 0 and p == 0 and i == 0): return None
        return {"d": day, "f": int(f), "p": int(p or 0), "i": int(i or 0)}
    except Exception as e:
        print("skip flow", day, e); return None


def world(kind, code):
    """해외 지수·주식의 지금 값 (한국 시간 기준 마지막 거래)."""
    try:
        r = requests.get(f"https://api.stock.naver.com/{kind}/{code}/basic", headers=H, timeout=10).json()
        p, pct = num(r.get("closePrice")), num(r.get("fluctuationsRatio"))
        t = (r.get("compareToPreviousPrice") or {}).get("name")
        if t == "FALLING" and pct: pct = -abs(pct)
        at = r.get("localTradedAt") or ""
        try: at = dt.datetime.fromisoformat(at).astimezone(KST).strftime("%Y-%m-%d %H:%M")
        except Exception: at = at[:16].replace("T", " ")
        return {"price": p, "pct": pct, "at": at} if p else None
    except Exception as e:
        print("skip", code, e); return None


def expiries(n=8):
    """오늘부터 다가오는 만기일 n개. 둘째 목요일이 휴장일이면 그 전 거래일."""
    try:
        import holidays
        kr = holidays.country_holidays("KR", years=range(today.year, today.year + 2))
    except Exception:
        kr = {}
    out, y, m = [], today.year, today.month
    while len(out) < n:
        d = dt.date(y, m, 1); d += dt.timedelta(days=(3 - d.weekday()) % 7 + 7)  # 둘째 목요일
        while d in kr or d.weekday() >= 5: d -= dt.timedelta(days=1)
        if d >= today:
            out.append({"d": d.isoformat(), "quarter": m % 3 == 0, "dday": (d - today).days})
        m += 1
        if m > 12: y, m = y + 1, 1
    return out


def hit_rates(rows, data_dir, lst):
    """관심종목마다: 외국인이 선물을 순매수한 날 다음 날 이 종목이 오른 비율, 순매도한 날 다음 날 오른 비율."""
    sig = {r["d"]: r["f"] for r in rows}
    out = []
    for x in lst:
        try: S = json.load(open(data_dir / f"{x['code']}.json"))["series"]
        except Exception: continue
        S = [(p["d"], p["c"]) for p in S if p.get("c")]
        buy = sell = bu = su = 0; same = n = 0
        for (d0, c0), (d1, c1) in zip(S, S[1:]):
            f = sig.get(d0)
            if f is None or f == 0: continue
            up = c1 > c0
            if f > 0: buy += 1; bu += up
            else: sell += 1; su += (not up)
        # 같은 날: 외국인 선물 방향과 그날 이 종목 방향이 같았는지 (함께 움직이는 정도)
        for (dp, cp), (d0, c0) in zip(S, S[1:]):
            f = sig.get(d0)
            if not f or c0 == cp: continue
            n += 1; same += (f > 0) == (c0 > cp)
        if buy + sell < 20: continue
        out.append({"code": x["code"], "name": x["name"], "buyN": buy, "buyUp": round(bu / buy * 100, 1) if buy else None,
                    "sellN": sell, "sellDn": round(su / sell * 100, 1) if sell else None,
                    "next": round((bu + su) / (buy + sell) * 100, 1), "same": round(same / n * 100, 1) if n else None, "n": buy + sell})
    return sorted(out, key=lambda r: -r["next"])


if __name__ == "__main__":
    out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "futures.json")
    lst_path = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else None
    fut, k200 = daily("FUT"), daily("KPI200")
    if len(fut) < 20: sys.exit("코스피200 선물 자료를 못 받았어요")
    km = dict(k200)
    # 베이시스 = 선물 종가 − 코스피200 지수 종가 (선물은 15:45, 지수는 15:30 마감이라 약간 차이가 있어요)
    basis = [[d, round(v, 2), km[d], round(v - km[d], 2)] for d, v in fut if d in km]
    try: info = requests.get(f"{M}/FUT/integration", headers=H, timeout=10).json()
    except Exception: info = {}
    days = [d for d, _ in fut][-FLOW_DAYS:]
    with ThreadPoolExecutor(8) as ex: rows = [r for r in ex.map(flow, days) if r]
    rows.sort(key=lambda r: r["d"])
    if len(rows) < 10: sys.exit("외국인 선물 순매수 자료를 못 받았어요")
    res = {"updatedAt": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "source": "네이버 증권",
           "contract": info.get("month"), "basis": basis, "flow": rows, "expiries": expiries(),
           "overnight": {k: v for k, v in (("SOX", world("index", ".SOX")), ("MU", world("stock", "MU.O")),
                                           ("NASDAQ", world("index", ".IXIC"))) if v}}
    if lst_path and lst_path.exists():
        res["hits"] = hit_rates(rows, lst_path.parent, json.load(open(lst_path)))
    json.dump(res, open(out, "w"), ensure_ascii=False, separators=(",", ":"))
    print("futures", len(basis), "basis days,", len(rows), "flow days,", len(res.get("hits", [])), "stocks", "->", out)
