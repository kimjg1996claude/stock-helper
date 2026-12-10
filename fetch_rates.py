"""금리(기준금리·국채 금리)를 모아 rates.json 으로 저장합니다.
사용법: python fetch_rates.py rates.json
네이버 증권 시장지표를 써요.
- policy: 한국·미국·일본·유럽 기준금리. 지금 값, 마지막 결정의 변동폭과 날짜
  (네이버는 기준금리의 과거 기록을 주지 않아서 흐름 그래프 대신 마지막 결정만 보여줘요)
- bonds: 국고채 3년·10년, 미국 국채 10년. 지금 값, 전일 대비, 최근 약 1년 치 [날짜, 값]
- call: 콜금리(1일) 1년 치. 한국은행 기준금리를 거의 그대로 따라가서 기준금리 흐름 대신 보여줘요
장단기 금리차(10년-3년), 한미 금리차는 화면에서 계산해요.
"""
import sys, json, datetime as dt, requests

H = {"User-Agent": "Mozilla/5.0"}
B = "https://m.stock.naver.com/front-api/marketIndex"
KST = dt.timezone(dt.timedelta(hours=9))
POLICY = [("KR", "KROCRT=ECIX", "한국은행"), ("US", "USFOMC=ECIX", "미국 연준"), ("JP", "JPINTN=ECIX", "일본은행"), ("EU", "EUECBR=ECIX", "유럽중앙은행")]
BONDS = [("KR3Y", "bond", "KR3YT=RR", "국고채 3년"), ("KR10Y", "bond", "KR10YT=RR", "국고채 10년"), ("US10Y", "bond", "US10YT=RR", "미국 국채 10년")]
CALL = ("CALL", "domesticInterest", "KRCALLBOKK", "콜금리 (1일)")
num = lambda s: float(str(s).replace(",", "")) if s not in (None, "", "-") else None
since = (dt.datetime.now(KST) - dt.timedelta(days=372)).strftime("%Y-%m-%d")


def signed(r):
    """네이버는 등락 '크기'만 줄 때가 있어서 방향은 fluctuationsType 으로 맞춰요."""
    d = num(r.get("fluctuations"))
    if d is not None and (r.get("fluctuationsType") or {}).get("name") == "FALLING": d = -abs(d)
    return d


def stamp(s):
    """한국 시간 'YYYY-MM-DD HH:MM' (미국 국채도 한국 시간으로 맞춰요)."""
    try: return dt.datetime.fromisoformat(s).astimezone(KST).strftime("%Y-%m-%d %H:%M")
    except Exception: return (s or "")[:16].replace("T", " ")


def policy_rates():
    r = requests.get(f"{B}/majors", params={"category": "bond"}, headers=H, timeout=10).json()["result"]
    by = {x.get("reutersCode"): x for x in r.get("standardInterest") or []}
    out = {}
    for k, code, name in POLICY:
        x = by.get(code)
        if not x or num(x.get("closePrice")) is None: print("skip policy", k); continue
        out[k] = {"name": name, "rate": num(x["closePrice"]), "chg": signed(x), "at": stamp(x.get("localTradedAt"))}
    return out


def now_rate(cat, code):
    """지금 금리 한 개 (productDetail)."""
    r = requests.get(f"{B}/productDetail", params={"category": cat, "reutersCode": code}, headers=H, timeout=10).json()["result"]
    # d: 그 시장의 거래일(그래프 날짜), at: 한국 시간 시각
    return {"rate": num(r.get("closePrice")), "chg": signed(r), "d": (r.get("localTradedAt") or "")[:10], "at": stamp(r.get("localTradedAt"))}


def series(cat, code):
    pts, page = {}, 1
    while page <= 10:  # 한 번에 60일 치까지 줘요. 1년이면 5~6번
        try:
            j = requests.get(f"{B}/prices", params={"category": cat, "reutersCode": code, "page": page, "pageSize": 60}, headers=H, timeout=10).json()
            rows = j.get("result") if isinstance(j.get("result"), list) else []
        except Exception as e:
            print("skip series", code, page, e); break
        for r in rows:
            d, v = (r.get("localTradedAt") or "")[:10], num(r.get("closePrice"))
            if d >= since and v: pts.setdefault(d, v)  # 최신 줄이 먼저 와요
        if len(rows) < 60 or (rows[-1].get("localTradedAt") or "") < since: break
        page += 1
    return sorted([d, v] for d, v in pts.items())


def live_rates():
    """fetch_live.py 가 5분마다 쓰는 지금 국채 금리."""
    return {k: now_rate(cat, code) for k, cat, code, _ in BONDS}


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "rates.json"
    res = {"updatedAt": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "source": "네이버 증권 시장지표", "policy": {}, "bonds": {}}
    try: res["policy"] = policy_rates()
    except Exception as e: print("skip policy", e)
    for k, cat, code, name in BONDS + [CALL]:
        x = {"name": name, "series": series(cat, code)}
        if k != "CALL":
            try: x.update(now_rate(cat, code))
            except Exception as e: print("skip now", k, e)
        if x.get("rate") is None and x["series"]:  # 지금 값을 못 받으면 마지막 일별 값으로
            x["rate"], x["d"], x["at"] = x["series"][-1][1], x["series"][-1][0], x["series"][-1][0]
        if x.get("chg") is None and len(x["series"]) > 1:  # 콜금리는 전일 대비를 따로 안 줘요
            x["chg"] = round(x["series"][-1][1] - x["series"][-2][1], 4)
        if x.get("rate") is None: print("skip", k, "(자료 없음)"); continue
        if k == "CALL": res["call"] = x
        else: res["bonds"][k] = x
        print("rate", k, x["rate"], x.get("chg"), len(x["series"]), "일")
    for k, x in res["policy"].items(): print("policy", k, x["rate"], x["chg"], x["at"])
    if not res["bonds"] and not res["policy"]: sys.exit("금리 자료를 하나도 못 받았어요")
    json.dump(res, open(out, "w"), ensure_ascii=False, separators=(",", ":"))
