"""watchlist.txt 의 각 줄(종목 코드 또는 종목 이름)을 종목 코드로 바꿔 출력합니다.
사용법: python resolve_watchlist.py watchlist.txt  ->  005930 042660 ...
이름은 네이버 증권 검색으로 찾고, 찾지 못한 줄은 건너뜁니다(경고만 출력).
"""
import re, sys, requests

path = sys.argv[1] if len(sys.argv) > 1 else "watchlist.txt"
codes = []
for raw in open(path, encoding="utf-8"):
    item = raw.split("#", 1)[0].strip()
    if not item:
        continue
    if re.fullmatch(r"[0-9][0-9A-Z]{5}", item):
        code = item
    else:
        try:
            r = requests.get("https://m.stock.naver.com/front-api/search/autoComplete",
                             params={"query": item, "target": "stock"},
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=15).json()
            items = [x for x in r["result"]["items"] if x.get("nationCode") == "KOR"]
        except Exception as e:
            print(f"경고: '{item}' 검색 실패 ({e})", file=sys.stderr); continue
        norm = lambda s: re.sub(r"\s+", "", s).lower()
        hit = next((x for x in items if norm(x["name"]) == norm(item)), items[0] if items else None)
        if not hit:
            print(f"경고: '{item}' 종목을 찾지 못했어요", file=sys.stderr); continue
        code = hit["code"]
        print(f"'{item}' -> {hit['name']} ({code})", file=sys.stderr)
    if code not in codes:
        codes.append(code)
print(" ".join(codes))
