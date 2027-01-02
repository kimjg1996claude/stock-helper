"""WTI 유가·천연가스의 하루 현물 가격 (미국 에너지정보청 EIA, 공개 자료). fetch_markets.py, fetch_macro.py 가 불러다 써요.
네이버가 2026-12-18 무렵부터 WTI·금·구리(뉴욕)·천연가스 선물의 과거 시세를 로그인해야 보여줘서 대신 써요.
EIA 자료를 매일 옮겨 두는 공개 저장소(github.com/datasets)에서 받아요. EIA가 1주에 한 번쯤 새 가격을 올려서 며칠 늦어요.
"""
import csv, io, requests

URL = {"WTI": "https://raw.githubusercontent.com/datasets/oil-prices/main/data/wti-daily.csv",
       "NATGAS": "https://raw.githubusercontent.com/datasets/natural-gas/main/data/daily.csv"}


def eia_series(key, since):
    """since(YYYY-MM-DD)부터의 [날짜, 값]. 받지 못하면 오류를 내요."""
    r = requests.get(URL[key], timeout=20); r.raise_for_status()
    out = []
    for row in list(csv.reader(io.StringIO(r.text)))[1:]:
        try: d, v = row[0], float(row[1])
        except (IndexError, ValueError): continue  # 빈 칸(휴일)
        if d >= since: out.append([d, v])
    return sorted(out)
