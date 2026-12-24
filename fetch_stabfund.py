"""증안펀드(증권시장안정펀드) 탭 자료를 stabfund.json 으로 저장합니다.
사용법: python fetch_stabfund.py stabfund.json
- info: 진행 단계·출자사·일지·과거 사례. 공시처럼 정해진 자료가 없어서 stabfund_info.json 에 손으로 정리해 둔 내용이에요 (asOf 가 정리한 날짜)
- kospi: 코스피 하루 종가 약 1년 치 (네이버 증권)
- flow: 코스피 투자자별 하루 순매수(억 원). 가동 준비 발표 약 3주 전(FLOW_FROM)부터
- cap: 코스피·코스닥 시가총액 합계(억 원, ETF 등은 빼요). 펀드 크기를 견주는 데 써요
- news: 네이버 증권 주요·속보·많이 본 뉴스에서 증안펀드가 나오는 기사
  네이버가 최근 10여 일 치만 주기 때문에, 이미 올라간 사이트의 stabfund.json 에서 지난 기사를 이어받아 쌓아요.
"""
import sys, os, re, json, html, pathlib, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import requests
from fetch_markets import series

H = {"User-Agent": "Mozilla/5.0"}
KST = dt.timezone(dt.timedelta(hours=9))
M = "https://m.stock.naver.com/api"
FLOW_FROM, FLOW_MAX = "2026-11-02", 250
NEWS_PAGES = {"mainnews": 100, "flashnews": 60, "ranknews": 5}  # 한 쪽에 20개. 네이버는 100쪽까지만 줘요
NEWS_DAYS, NEWS_MAX = 120, 60
WORD = re.compile(r"증안\s?펀드|증시\s?안정\s?펀드|(?:증권)?시장\s?안정(?:화)?\s?펀드")
BOND = re.compile(r"채권\s?시장\s?안정(?:화)?\s?펀드")  # 채안펀드는 다른 펀드예요
TAGS = [("규모", r"증액|확대|20조|40조|늘리|키우"), ("매수", r"집행|투입|매수|매입"), ("납입", r"납입|캐피[탈털]콜"), ("규제", r"규제|위험가중|자본비율|건전성")]
num = lambda s: float(str(s).replace(",", "").replace("+", "")) if s not in (None, "", "-") else None
now = dt.datetime.now(KST)


def flow(day):
    """그날 코스피 투자자별 순매수 (억 원)."""
    b = day.replace("-", "")
    try:
        r = requests.get(f"{M}/index/KOSPI/trend", params={"bizdate": b}, headers=H, timeout=10).json()
        f, i, p = num(r.get("foreignValue")), num(r.get("institutionalValue")), num(r.get("personalValue"))
        if r.get("bizdate") != b or f is None or i is None or (f == 0 and i == 0): return None
        return {"d": day, "f": int(f), "i": int(i), "p": int(p or 0)}
    except Exception as e:
        print("skip flow", day, e); return None


def market_cap():
    """코스피·코스닥 상장 주식의 시가총액 합계 (억 원). 한 쪽이라도 못 받으면 값을 내지 않아요."""
    def page(mk, p):
        r = requests.get(f"{M}/stocks/marketValue/{mk}", params={"page": p, "pageSize": 100}, headers=H, timeout=15)
        r.raise_for_status(); return r.json()
    total = 0
    for mk in ("KOSPI", "KOSDAQ"):
        first = page(mk, 1); n = -(-first["totalCount"] // 100)
        with ThreadPoolExecutor(6) as ex: rest = list(ex.map(lambda p: page(mk, p), range(2, n + 1)))
        total += sum(num(x.get("marketValueRaw")) or 0 for j in [first, *rest] for x in j["stocks"] if x.get("stockEndType") == "stock")
    return round(total / 1e8) or None


def news_page(cat, p):
    try:
        j = requests.get(f"{M}/news/list", params={"category": cat, "page": p, "pageSize": 20}, headers=H, timeout=15).json()
        return j if isinstance(j, list) else []
    except Exception: return []


def fresh_news():
    jobs = [(c, p) for c, n in NEWS_PAGES.items() for p in range(1, n + 1)]
    with ThreadPoolExecutor(8) as ex: rows = [x for r in ex.map(lambda a: news_page(*a), jobs) for x in r]
    print("뉴스", len(rows), "건 살펴봄")
    out = []
    for x in rows:
        t, s = (html.unescape(x.get(k) or "").strip() for k in ("tit", "subcontent"))
        d, oid, aid = str(x.get("dt") or ""), str(x.get("oid") or ""), str(x.get("aid") or "")
        if not WORD.search(BOND.sub("", f"{t} {s}")) or not re.fullmatch(r"\d{14}", d) or not (oid.isdigit() and aid.isdigit()): continue
        out.append({"at": f"{d[:4]}-{d[4:6]}-{d[6:8]} {d[8:10]}:{d[10:12]}", "t": t, "s": s, "o": x.get("ohnm") or "", "id": f"{oid}/{aid}",
                    "tags": [k for k, p in TAGS if re.search(p, t)], "main": bool(WORD.search(t))})
    return out


def old_news():
    """이미 올라간 사이트(GitHub Pages)에 있는 지난 기사."""
    owner, _, repo = os.environ.get("GITHUB_REPOSITORY", "").partition("/")
    if not repo: return []
    try:
        r = requests.get(f"https://{owner}.github.io/{repo}/data/stabfund.json", headers=H, timeout=15)
        if r.status_code == 404: return []
        r.raise_for_status(); return r.json().get("news") or []
    except Exception as e:
        print("지난 기사를 이어받지 못했어요", e); return []


def merge_news(new, old):
    since = (now - dt.timedelta(days=NEWS_DAYS)).strftime("%Y-%m-%d")
    out, ids, titles = [], set(), set()
    for x in sorted([*new, *old], key=lambda x: x["at"], reverse=True):
        k = re.sub(r"\W", "", x["t"])
        if x["at"] < since or x["id"] in ids or k in titles: continue
        ids.add(x["id"]); titles.add(k); out.append(x)
    return out[:NEWS_MAX]


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "stabfund.json"
    info = json.load(open(pathlib.Path(__file__).parent / "stabfund_info.json", encoding="utf-8"))
    res = {"updatedAt": now.strftime("%Y-%m-%d %H:%M"), "info": info, "kospi": [], "flow": [], "cap": None, "news": []}
    # 하나를 못 받아도 나머지는 보여줘요 (쌓아 온 기사도 잃지 않게요)
    res["kospi"] = series("kr", "KOSPI")
    days = [d for d, _ in res["kospi"] if d >= FLOW_FROM][-FLOW_MAX:]
    with ThreadPoolExecutor(8) as ex: res["flow"] = [r for r in ex.map(flow, days) if r]
    try: res["cap"] = market_cap()
    except Exception as e: print("skip 시가총액", e)
    res["news"] = merge_news(fresh_news(), old_news())
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("stabfund", len(res["kospi"]), "일,", len(res["flow"]), "일 수급,", f"시총 {res['cap']}억,", len(res["news"]), "기사 ->", out)
