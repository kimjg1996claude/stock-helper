"""네이버 증권에서 일별 시세(시가·고가·저가·종가·거래량)를 가져옵니다. 다른 스크립트가 불러다 써요.
네이버는 한 번에 3,000일 치까지만 줘요(넘으면 403 거절, 2026-12-31 무렵부터).
FinanceDataReader는 늘 6,000일 치를 요청해서 거절당하므로 여기서 직접 요청해요.
"""
import io, re, requests, pandas as pd

MAX_DAYS = 3000  # 약 12년 치. 백테스트에 쓰는 10년 반(약 2,600일)보다 넉넉해요


def daily_prices(code, start):
    """start(YYYY-MM-DD)부터 오늘까지의 일별 시세. 받지 못하면 이유를 담아 오류를 내요."""
    r = requests.get("https://fchart.stock.naver.com/sise.nhn", headers={"User-Agent": "Mozilla/5.0"}, timeout=20,
                     params={"symbol": code, "timeframe": "day", "count": MAX_DAYS, "requestType": 0})
    r.raise_for_status()
    rows = re.findall(r'<item data="(.*?)" />', r.text)
    if not rows:
        raise RuntimeError(f"{code}: 네이버 일별 시세가 비어 있어요")
    df = pd.read_csv(io.StringIO("\n".join(rows)), sep="|", header=None, dtype={0: str},
                     names=["Date", "Open", "High", "Low", "Close", "Volume"])
    df["Date"] = pd.to_datetime(df["Date"], format="%Y%m%d")
    return df.set_index("Date").sort_index().loc[start:]
