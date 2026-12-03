"""장중 시세(5분 간격)를 모아 live.json 으로 저장합니다.
사용법: python fetch_live.py live.json 005930 042660 ...
네이버 증권에서 종목마다 지금 가격·전일 대비와 오늘의 분 단위 가격을 가져와 5분 간격으로 줄여 저장해요.
GitHub Actions(.github/workflows/live.yml)가 장 시간 동안 5분마다 실행해서 'live' 브랜치에 올려요.
"""
import sys, json, re, datetime as dt, requests
out, codes = sys.argv[1], sys.argv[2:]
H = {"User-Agent": "Mozilla/5.0"}
KST = dt.timezone(dt.timedelta(hours=9))
now = dt.datetime.now(KST)
num = lambda s: float(str(s).replace(",", "")) if s not in (None, "", "-") else None
res = {"updatedAt": now.strftime("%Y-%m-%d %H:%M"), "stocks": {}}
for code in codes:
    try:
        b = requests.get(f"https://m.stock.naver.com/api/stock/{code}/basic", headers=H, timeout=10).json()
        price, chg, pct = num(b.get("closePrice")), num(b.get("compareToPreviousClosePrice")), num(b.get("fluctuationsRatio"))
        if (b.get("compareToPreviousPrice") or {}).get("name") in ("FALLING", "LOWER_LIMIT"):
            chg, pct = -abs(chg or 0), -abs(pct or 0)
        t = b.get("localTradedAt") or ""
        s = {"name": b.get("stockName"), "price": price, "chg": chg, "pct": pct,
             "prev": price - chg if price is not None and chg is not None else None,
             "status": b.get("marketStatus"), "tradedAt": t[:16].replace("T", " ")}
    except Exception as e:
        print("skip", code, e); continue
    try:  # 오늘 분 단위 가격 -> 5분 간격 (KRX 정규장 09:00~15:30)
        x = requests.get("https://fchart.stock.naver.com/sise.nhn", params={"symbol": code, "timeframe": "minute", "count": 500, "requestType": 0}, headers=H, timeout=10).text
        day = t[:10].replace("-", "") if t else now.strftime("%Y%m%d")
        pts = {}
        for m in re.finditer(r'data="(\d{12})\|[^|]*\|[^|]*\|[^|]*\|(\d+)\|', x):
            ts, c = m.group(1), int(m.group(2))
            if ts[:8] != day or not ("0900" <= ts[8:] <= "1530"): continue
            hm = ts[8:]; k = f"{hm[:2]}:{int(hm[2:]) // 5 * 5:02d}"
            pts[k] = c  # 5분 구간의 마지막 가격
        s["intraday"] = sorted(pts.items())
    except Exception as e:
        print("no intraday", code, e)
    res["stocks"][code] = s
json.dump(res, open(out, "w"), ensure_ascii=False, separators=(",", ":"))
print("live:", len(res["stocks"]), "종목", res["updatedAt"])
