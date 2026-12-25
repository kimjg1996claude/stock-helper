"""주요펀드 탭(증안펀드·국민성장펀드·한국형 국부펀드) 자료를 funds.json 으로 저장합니다.
사용법: python fetch_funds.py funds.json
- funds: 펀드마다 진행 단계·산 종목·재원·일지. 정해진 자료가 없어서 funds_info.json 에 손으로 정리해 둔 내용이에요 (펀드마다 asOf 가 정리한 날짜)
  펀드를 더하려면 funds_info.json 의 funds 에 한 덩어리를 넣고, 아래 WORDS 에 뉴스 찾는 말을 넣으면 돼요.
  holds: 산 종목, plan: 살 예정이라고 밝힌 것, est: 분야별 예상(공식 발표가 아니라 분야 배분 × 대표 ETF 종목 비중으로 계산), loans: 대출
- quotes: 산 종목·살 예정 종목·예상 종목의 지금 주가와 시장 (네이버 증권)
- etf: est 에 적은 분야별 대표 ETF 의 상위 10종목 비중 (네이버 증권)
- kospi, flow, caps: 증안펀드 화면에 쓰는 코스피 종가 1년 치, 투자자별 하루 순매수(억 원), 시장별 시가총액 합계(억 원, ETF 등은 빼요). cap 은 두 시장을 더한 값
- picks: 국민성장펀드가 산 양·살 예정·분야 계획에 회사 실적과 주가를 더해 종목을 나눈 결과. 규칙은 fund_picks.py 에 있어요
- news: 펀드별 기사. 네이버 증권 주요·속보·많이 본 뉴스에서 찾아요.
  네이버가 최근 10여 일 치만 주기 때문에, 이미 올라간 사이트의 자료에서 지난 기사를 이어받아 쌓아요.
"""
import sys, os, re, json, html, pathlib, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import requests
from fetch_markets import series
from fund_picks import build as build_picks

H = {"User-Agent": "Mozilla/5.0"}
KST = dt.timezone(dt.timedelta(hours=9))
M = "https://m.stock.naver.com/api"
FLOW_FROM, FLOW_MAX = "2026-11-02", 250
ETF_SHOW = 6  # 분야마다 보여주는 종목 수
NEWS_PAGES = {"mainnews": 100, "flashnews": 60, "ranknews": 5}  # 한 쪽에 20개. 네이버는 100쪽까지만 줘요
NEWS_DAYS, NEWS_MAX = 120, 60
BOND = re.compile(r"채권\s?시장\s?안정(?:화)?\s?펀드")  # 채안펀드는 증안펀드와 다른 펀드예요
WORDS = {
    "stab": re.compile(r"증안\s?펀드|증시\s?안정\s?펀드|(?:증권)?시장\s?안정(?:화)?\s?펀드"),
    "growth": re.compile(r"국민\s?(?:참여형?\s?)?성장\s?펀드|첨단전략산업기금"),
    # 다른 나라 국부펀드 기사가 많아서, 한국 것임을 알 수 있는 말이 함께 있을 때만 골라요
    "swf": re.compile(r"(?:한국형|한국판|전략형|K)[\s-]?국부\s?펀드|(?=.*국부\s?펀드)(?=.*(?:한국투자공사|KIC|전략투자계정|재경부|재정경제부|물납))|전략투자계정"),
}
TAGS = [("규모", r"증액|확대|\d+조|늘리|키우"), ("투자", r"집행|투입|투자|매수|매입|지분"), ("납입", r"납입|캐피[탈털]콜"), ("대출", r"대출|융자"), ("법·규제", r"규제|법안|개정안|국회|위험가중|건전성")]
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


def market_caps():
    """코스피·코스닥 상장 주식의 시가총액 합계 {시장: 억 원}. 한 쪽이라도 못 받으면 값을 내지 않아요."""
    def page(mk, p):
        r = requests.get(f"{M}/stocks/marketValue/{mk}", params={"page": p, "pageSize": 100}, headers=H, timeout=15)
        r.raise_for_status(); return r.json()
    out = {}
    for mk in ("KOSPI", "KOSDAQ"):
        first = page(mk, 1); n = -(-first["totalCount"] // 100)
        with ThreadPoolExecutor(6) as ex: rest = list(ex.map(lambda p: page(mk, p), range(2, n + 1)))
        out[mk] = round(sum(num(x.get("marketValueRaw")) or 0 for j in [first, *rest] for x in j["stocks"] if x.get("stockEndType") == "stock") / 1e8)
    return out if all(out.values()) else None


def news_page(cat, p):
    try:
        j = requests.get(f"{M}/news/list", params={"category": cat, "page": p, "pageSize": 20}, headers=H, timeout=15).json()
        return j if isinstance(j, list) else []
    except Exception: return []


def fresh_news():
    """펀드별 새 기사 {펀드: [기사]}"""
    jobs = [(c, p) for c, n in NEWS_PAGES.items() for p in range(1, n + 1)]
    with ThreadPoolExecutor(8) as ex: rows = [x for r in ex.map(lambda a: news_page(*a), jobs) for x in r]
    print("뉴스", len(rows), "건 살펴봄")
    out = {k: [] for k in WORDS}
    for x in rows:
        t, s = (html.unescape(x.get(k) or "").strip() for k in ("tit", "subcontent"))
        d, oid, aid = str(x.get("dt") or ""), str(x.get("oid") or ""), str(x.get("aid") or "")
        if not re.fullmatch(r"\d{14}", d) or not (oid.isdigit() and aid.isdigit()): continue
        for k, w in WORDS.items():
            if not w.search(BOND.sub("", f"{t} {s}".replace("\n", " "))): continue
            out[k].append({"at": f"{d[:4]}-{d[4:6]}-{d[6:8]} {d[8:10]}:{d[10:12]}", "t": t, "o": x.get("ohnm") or "", "id": f"{oid}/{aid}",
                           "tags": [n for n, p in TAGS if re.search(p, t)], "main": bool(w.search(BOND.sub("", t)))})
    return out


def old_news():
    """이미 올라간 사이트(GitHub Pages)에 있는 지난 기사 {펀드: [기사]}. 예전 증안펀드 탭 자료(stabfund.json)도 이어받아요."""
    owner, _, repo = os.environ.get("GITHUB_REPOSITORY", "").partition("/")
    if not repo: return {}
    for f in ("funds.json", "stabfund.json"):
        try:
            r = requests.get(f"https://{owner}.github.io/{repo}/data/{f}", headers=H, timeout=15)
            if r.status_code == 404: continue
            r.raise_for_status(); n = r.json().get("news") or {}
            n = n if isinstance(n, dict) else {"stab": n}
            print("이어받은 기사", {k: len(v) for k, v in n.items()}); return n
        except Exception as e: print("지난 기사를 이어받지 못했어요", f, e)
    return {}


def quote(code):
    try:
        r = requests.get(f"{M}/stock/{code}/basic", headers=H, timeout=10).json()
        p, c = num(r.get("closePrice")), num(r.get("fluctuationsRatio"))
        if (r.get("compareToPreviousPrice") or {}).get("name") in ("FALLING", "LOWER_LIMIT") and c: c = -abs(c)
        return {"n": r.get("stockName"), "p": p, "c": c, "d": (r.get("localTradedAt") or "")[:10], "m": (r.get("stockExchangeType") or {}).get("nameEng")} if p else None
    except Exception as e:
        print("skip 주가", code, e); return None


def etf_top(code):
    r = requests.get(f"{M}/stock/{code}/etfAnalysis", headers=H, timeout=10).json()
    top = [{"code": x["itemCode"], "n": x["itemName"], "w": num(str(x.get("etfWeight") or "").rstrip("%"))} for x in r.get("etfTop10MajorConstituentAssets") or []
           if re.fullmatch(r"[0-9A-Z]{6}", x.get("itemCode") or "")]
    return {"code": code, "n": r.get("itemName"), "top": [x for x in top if x["w"]]} if top else None


def merge_news(new, old):
    since = (now - dt.timedelta(days=NEWS_DAYS)).strftime("%Y-%m-%d")
    out, ids, titles = [], set(), set()
    for x in sorted([*new, *old], key=lambda x: x["at"], reverse=True):
        k = re.sub(r"\W", "", x["t"])
        if x["at"] < since or x["id"] in ids or k in titles: continue
        ids.add(x["id"]); titles.add(k); out.append(x)
    return out[:NEWS_MAX]


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "funds.json"
    info = json.load(open(pathlib.Path(__file__).parent / "funds_info.json", encoding="utf-8"))
    res = {"updatedAt": now.strftime("%Y-%m-%d %H:%M"), "funds": info["funds"], "kospi": [], "flow": [], "cap": None, "caps": None, "etf": {}, "quotes": {}, "news": {}}
    # 하나를 못 받아도 나머지는 보여줘요 (쌓아 온 기사도 잃지 않게요)
    res["kospi"] = series("kr", "KOSPI")
    days = [d for d, _ in res["kospi"] if d >= FLOW_FROM][-FLOW_MAX:]
    with ThreadPoolExecutor(8) as ex: res["flow"] = [r for r in ex.map(flow, days) if r]
    try:
        res["caps"] = market_caps()
        if res["caps"]: res["cap"] = sum(res["caps"].values())
    except Exception as e: print("skip 시가총액", e)
    def top(c):
        try: return etf_top(c)
        except Exception as e: print("skip ETF", c, e)
    etfs = sorted({c["etf"] for f in info["funds"] for c in (f.get("est") or {}).get("cats", []) if c.get("etf")})
    with ThreadPoolExecutor(8) as ex: res["etf"] = {c: t for c, t in zip(etfs, ex.map(top, etfs)) if t}
    listed = [x for f in info["funds"] for x in [*f.get("holds", []), *f.get("loans", []), *(f.get("plan") or {}).get("stocks", []), *(f.get("give") or {}).get("items", [])]]
    codes = sorted({x["code"] for x in [*listed, *(x for e in res["etf"].values() for x in e["top"][:ETF_SHOW])] if x.get("code")})
    with ThreadPoolExecutor(8) as ex: res["quotes"] = {c: q for c, q in zip(codes, ex.map(quote, codes)) if q}
    res["picks"] = {}
    for f in info["funds"]:
        if not f.get("picks"): continue
        try: res["picks"][f["id"]] = build_picks(f, res["etf"])
        except Exception as e: print("skip 종목 나누기", f["id"], e)
    for e in res["etf"].values(): e["top"] = e["top"][:ETF_SHOW]  # 화면에는 앞의 종목만 보여줘요
    new, old = fresh_news(), old_news()
    res["news"] = {k: merge_news(new[k], old.get(k) or []) for k in WORDS}
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("funds", len(res["funds"]), "개,", len(res["kospi"]), "일,", len(res["flow"]), "일 수급,", f"시총 {res['cap']}억,", f"주가 {len(res['quotes'])}/{len(codes)}종목,", f"ETF {len(res['etf'])}/{len(etfs)}개,", "나눈 종목", {k: len(v["rows"]) for k, v in res["picks"].items()}, "기사", {k: len(v) for k, v in res["news"].items()}, "->", out)
