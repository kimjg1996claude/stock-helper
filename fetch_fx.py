"""환율(달러·엔화·유로 → 원화)을 모아 fx.json 으로 저장합니다.
사용법: python fetch_fx.py fx.json
네이버 증권의 하나은행 고시 환율(매매기준율)을 써요. 엔화는 100엔 기준이에요.
- now: 지금 환율, 전일 대비, 고시 시각
- series: 최근 약 1년 치 하루 마지막 고시 환율 [날짜, 값]
달러↔엔, 유로↔달러 같은 교차 환율은 화면에서 원화 환율로 나눠 계산해요.
"""
import sys, json, datetime as dt, requests

H = {"User-Agent": "Mozilla/5.0"}
B = "https://m.stock.naver.com/front-api/marketIndex"
CUR = [("USD", "미국 달러", 1), ("JPY", "일본 엔", 100), ("EUR", "유럽 유로", 1)]
KST = dt.timezone(dt.timedelta(hours=9))
num = lambda s: float(str(s).replace(",", "")) if s not in (None, "", "-") else None
since = (dt.datetime.now(KST) - dt.timedelta(days=372)).strftime("%Y-%m-%d")


def now_rate(c):
    """지금 환율 한 개 (productDetail)."""
    r = requests.get(f"{B}/productDetail", params={"category": "exchange", "reutersCode": f"FX_{c}KRW"}, headers=H, timeout=10).json()["result"]
    p, d = num(r.get("closePrice")), num(r.get("fluctuations"))
    # 네이버는 등락 '크기'만 주고 방향은 fluctuationsType 으로 줘요 (2 상승, 5 하락)
    if d is not None and (r.get("fluctuationsType") or {}).get("name") == "FALLING": d = -abs(d)
    return {"price": p, "chg": d, "pct": round(d / (p - d) * 100, 2) if p and d is not None and p - d else None,
            "at": (r.get("localTradedAt") or "")[:16].replace("T", " ")}


if __name__ == "__main__":  # fetch_live.py 는 now_rate 만 가져다 써요
    out = sys.argv[1] if len(sys.argv) > 1 else "fx.json"
    res = {"updatedAt": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "source": "하나은행 고시 환율 (네이버 증권)", "cur": {}}
    for c, name, unit in CUR:
        x = {"name": name, "unit": unit, "series": []}
        try: x.update(now_rate(c))
        except Exception as e: print("skip now", c, e)
        pts, page = {}, 1
        while page <= 10:  # 한 번에 60일 치까지 줘요. 1년이면 5~6번
            try:
                j = requests.get(f"{B}/prices", params={"category": "exchange", "reutersCode": f"FX_{c}KRW", "page": page, "pageSize": 60}, headers=H, timeout=10).json()
                rows = j.get("result") if isinstance(j.get("result"), list) else []
            except Exception as e:
                print("skip series", c, page, e); break
            for r in rows:
                d, v = (r.get("localTradedAt") or "")[:10], num(r.get("closePrice"))
                if d >= since and v: pts[d] = v
            if len(rows) < 60 or not rows or (rows[-1].get("localTradedAt") or "") < since: break
            page += 1
        x["series"] = sorted([d, v] for d, v in pts.items())
        if x.get("price") is None and x["series"]:  # 지금 환율을 못 받으면 마지막 일별 값으로
            x["price"], x["at"] = x["series"][-1][1], x["series"][-1][0]
        if x.get("price") is None: print("skip", c, "(자료 없음)"); continue
        res["cur"][c] = x
        print("fx", c, x["price"], x.get("chg"), len(x["series"]), "일")
    if not res["cur"]: sys.exit("환율 자료를 하나도 못 받았어요")
    json.dump(res, open(out, "w"), ensure_ascii=False, separators=(",", ":"))
