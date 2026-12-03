"""주식도우미: 종목 하나의 투자자별(외국인·기관·개인) 일별 순매수를 최근 약 1년치 모아 JSON으로 저장합니다.
사용법: python fetch_flow.py 005930 out.json
데이터: 네이버 증권 투자자별 매매동향 (로그인 필요 없음). 단위는 주(株)이고, 금액은 그날 종가로 곱해 어림한 값이에요.
"""
import sys, json, pathlib, datetime as dt
import requests

code = sys.argv[1] if len(sys.argv) > 1 else "005930"
out = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else f"flow_{code}.json")
URL = f"https://m.stock.naver.com/api/stock/{code}/trend"
H = {"User-Agent": "Mozilla/5.0"}
WANT = 250  # 약 1년 (거래일 기준)


def n(x, kind=int):
    x = str(x).replace(",", "").replace("+", "").replace("%", "").strip()
    try: return kind(x)
    except ValueError: return None


rows, before = {}, None
for _ in range(8):  # 한 번에 60일씩, 최대 8번
    q = {"pageSize": 60, **({"bizdate": before} if before else {})}
    page = requests.get(URL, params=q, headers=H, timeout=15).json()
    if not page: break
    for r in page:
        d = r.get("bizdate", "")
        if len(d) != 8 or d in rows: continue
        c = n(r.get("closePrice"))
        f, i, p = n(r.get("foreignerPureBuyQuant")), n(r.get("organPureBuyQuant")), n(r.get("individualPureBuyQuant"))
        if c is None or f is None: continue
        rows[d] = {"d": f"{d[:4]}-{d[4:6]}-{d[6:]}", "c": c, "f": f, "i": i, "p": p, "h": n(r.get("foreignerHoldRatio"), float)}
    oldest = min(rows) if rows else None
    if len(rows) >= WANT or oldest == before: break
    before = oldest

rows = sorted(rows.values(), key=lambda r: r["d"])[-WANT:]
if len(rows) < 20:
    sys.exit("투자자별 매매 자료가 너무 적어요 (상장 직후일 수 있어요)")
res = {"rows": rows, "fetchedAt": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST")}
json.dump(res, open(out, "w"), ensure_ascii=False)
print("saved", out, len(rows), "days", rows[0]["d"], "~", rows[-1]["d"])
