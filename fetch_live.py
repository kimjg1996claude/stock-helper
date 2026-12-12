"""장중 시세(5분 간격)를 모아 live.json 으로 저장합니다.
사용법: python fetch_live.py live.json 005930 042660 ...
네이버 증권에서 종목마다 지금 가격·전일 대비와 오늘의 분 단위 가격을 가져와 5분 간격으로 줄여 저장해요.
GitHub Actions(.github/workflows/live.yml)가 장 시간 동안 5분마다 실행해서 'live' 브랜치에 올려요.

주의할 점 (가격이 리포트와 달라지지 않게):
- 오후 3시 20분부터는 거래소(KRX)가 종가 동시호가에 들어가고, 대체거래소(넥스트레이드)는 저녁 8시까지 거래를 계속해요.
  이때 네이버의 '현재가'와 분 단위 가격에는 넥스트레이드 가격이 섞여서, 거래소 정규장 종가와 달라져요.
  그래서 분 단위 가격은 09:00~15:19만 쓰고, 정규장이 끝난 뒤의 가격은 '일별 시세'(거래소 종가)에서 가져와요.
- 'status'는 네이버 값을 그대로 쓰지 않고, 거래소 정규장 시간(평일 09:00~15:30)인지로 정해요.
  (네이버는 넥스트레이드 시간외 거래 중에도 'OPEN'이라고 줘요.)
- 거래정지 종목은 halted=true 로 표시해요. 이때 가격은 움직이지 않으니 등락률을 계산하지 않아요.
끝나는 코드: 0 = 정상, 3 = 오늘 장이 열리지 않은 것 같음(휴장일)
"""
import sys, json, re, datetime as dt, requests
out, codes = sys.argv[1], sys.argv[2:]
H = {"User-Agent": "Mozilla/5.0"}
KST = dt.timezone(dt.timedelta(hours=9))
now = dt.datetime.now(KST)
today, hm_now = now.strftime("%Y-%m-%d"), now.strftime("%H%M")
regular = now.weekday() < 5 and "0900" <= hm_now < "1530"   # 거래소 정규장 시간
after = hm_now >= "1530"                                       # 정규장 끝남 (종가 확정 시각 이후)
num = lambda s: float(str(s).replace(",", "")) if s not in (None, "", "-") else None
res = {"updatedAt": now.strftime("%Y-%m-%d %H:%M"), "session": "regular" if regular else "closed", "stocks": {}}
traded_today = 0
for code in codes:
    try:
        b = requests.get(f"https://m.stock.naver.com/api/stock/{code}/basic", headers=H, timeout=10).json()
        halted = (b.get("tradeStopType") or {}).get("name") not in (None, "TRADING") or b.get("tradableStatus") == "halt"
        price = num(b.get("closePrice"))
        t = (b.get("localTradedAt") or "")[:16].replace("T", " ")
        s = {"name": b.get("stockName"), "price": price, "halted": halted,
             "status": "OPEN" if regular and b.get("marketStatus") == "OPEN" and not halted else "CLOSE",
             "tradedAt": t, "final": False}
    except Exception as e:
        print("skip", code, e); continue
    pts = {}
    try:  # 오늘 분 단위 가격 -> 5분 간격 (거래소 연속 거래 시간 09:00~15:19만)
        x = requests.get("https://fchart.stock.naver.com/sise.nhn", params={"symbol": code, "timeframe": "minute", "count": 500, "requestType": 0}, headers=H, timeout=10).text
        day = today.replace("-", "")
        for m in re.finditer(r'data="(\d{12})\|[^|]*\|[^|]*\|[^|]*\|(\d+)\|', x):
            ts, c = m.group(1), int(m.group(2))
            if ts[:8] != day or not ("0900" <= ts[8:] < "1520"): continue
            hm = ts[8:]; k = f"{hm[:2]}:{int(hm[2:]) // 5 * 5:02d}"
            pts[k] = c  # 5분 구간의 마지막 가격
    except Exception as e:
        print("no intraday", code, e)
    if not halted and not regular:  # 정규장 밖에서는 거래소 일별 종가(가장 최근 거래일)를 써요
        try:
            p = requests.get(f"https://m.stock.naver.com/api/stock/{code}/price", params={"pageSize": 1, "page": 1}, headers=H, timeout=10).json()
            d0 = p[0].get("localTradedAt") if p else None
            # 오늘 장이 끝났는데 일별 시세에 아직 오늘 종가가 없으면 아래에서 15:19까지의 마지막 가격을 잠정으로 써요
            if d0 and num(p[0].get("closePrice")) and not (after and d0 < today and pts):
                s["price"], s["final"], s["tradedAt"] = num(p[0]["closePrice"]), True, d0 + " 15:30"
        except Exception as e:
            print("no daily close", code, e)
        if not s["final"] and pts:
            k = max(pts); s["price"], s["tradedAt"] = pts[k], f"{today} {k}"
    if pts or s["tradedAt"][:10] == today and s["final"]: traded_today += 1
    s["intraday"] = sorted(pts.items())
    res["stocks"][code] = s
# 환율(환율 탭용): 장중에도 5분마다 지금 환율을 같이 넣어요. 실패해도 주식 시세는 그대로 올려요.
try:
    from fetch_fx import now_rate
    res["fx"] = {c: now_rate(c) for c in ("USD", "JPY", "EUR")}
except Exception as e:
    print("no fx", e)
# 국채 금리(금리 탭용)도 같은 방식으로 5분마다 넣어요.
try:
    from fetch_rates import live_rates
    res["rates"] = live_rates()
except Exception as e:
    print("no rates", e)
# 시장지표(시장지표 탭용): 지수·유가·금·VIX 지금 값도 5분마다 넣어요.
try:
    from fetch_markets import live_markets
    res["markets"] = live_markets()
except Exception as e:
    print("no markets", e)
json.dump(res, open(out, "w"), ensure_ascii=False, separators=(",", ":"))
print("live:", len(res["stocks"]), "종목", res["updatedAt"], res["session"], f"오늘 거래된 종목 {traded_today}")
# 휴장일 감지: 09:20이 지났는데 오늘 거래된 종목이 하나도 없으면 3으로 끝나요 (반복 실행을 멈추는 데 써요)
sys.exit(3 if now.weekday() < 5 and hm_now >= "0920" and res["stocks"] and traded_today == 0 else 0)
