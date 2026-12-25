"""펀드가 산 양, 살 예정, 분야 계획에 회사 실적·주가를 더해 종목을 세 묶음으로 나눕니다. fetch_funds.py 가 불러 써요.

펀드 쪽 점수
  이미 샀어요 +2 (납입을 확인하지 못했으면 +1) · 살 예정 +1 · 대출받음 +1
  분야 배분에서 확인된 투자·대출·예정을 뺀 몫이 10조 원 이상 +1 · 내년 중점 분야 +1 · 코스닥 +1 (운용사 펀드가 중소·중견기업 중심이라는 규칙에 따른 추정)
  코스피이면서 시가총액 10조 원 이상이고 산 적·살 예정이 없으면 −1 (대기업은 지분보다 대출을 받아 온 데 따른 추정)
회사 쪽 점수
  영업이익 흑자 +1 / 적자 −1 · 영업이익이 1년 전보다 10% 넘게 늘면 +1 / 줄면 −1
  PER 15배 이하 +1 / 50배 초과 −1 · 주가가 60일 평균보다 높으면 +1 / 10% 넘게 낮으면 −1
  부채비율 200% 초과 −1, 300% 초과 −2 · 펀드 쪽 투자자가 지금 주가보다 20% 넘게 싸게 산 채권·우선주가 있으면 −1 (나중에 주식으로 바꿔 팔 수 있어요)
묶음
  조심(bad): 영업적자이거나 회사 점수가 −1 이하
  살펴볼 만함(good): 위에 걸리지 않고 펀드 점수 2 이상, 회사 점수 2 이상이고 PER 이 50배를 넘지 않음
  엇갈림(mid): 나머지. 실적 자료가 없어도 여기에 넣어요
과거 수익률로 검증한 규칙이 아니라, 읽고 판단할 거리를 정리하는 규칙이에요.
"""
import re
from concurrent.futures import ThreadPoolExecutor
import requests

H = {"User-Agent": "Mozilla/5.0"}
M = "https://m.stock.naver.com/api/stock"
ROOM = BIG = 100000  # 10조 원 (단위: 억 원)


def num(s):
    m = re.search(r"-?[\d,]*\.?\d+", str(s or ""))
    return float(m.group().replace(",", "")) if m else None


def eok(s):
    """'2조 7,261억' → 27261"""
    m = re.fullmatch(r"(?:([\d,]+)조)?\s*(?:([\d,]+)억)?", str(s or "").strip())
    return sum(int((x or "0").replace(",", "")) * k for x, k in zip(m.groups(), (10000, 1))) if m and any(m.groups()) else None


def change(j):
    c = num(j.get("fluctuationsRatio"))
    return -abs(c) if c and (j.get("compareToPreviousPrice") or {}).get("name") in ("FALLING", "LOWER_LIMIT") else c


def get(url, **params):
    for i in range(2):
        try:
            r = requests.get(url, params=params, headers=H, timeout=12); r.raise_for_status(); return r.json()
        except Exception:
            if i: raise


def metrics(code):
    """종목 하나의 주가·실적. 못 받은 값은 None."""
    m = {"code": code}
    try:
        j = get(f"{M}/{code}/basic")
        m.update(n=j.get("stockName"), p=num(j.get("closePrice")), chg=change(j), m=(j.get("stockExchangeType") or {}).get("nameEng"))
        info = get(f"{M}/{code}/integration")
        t = {x["code"]: x["value"] for x in info.get("totalInfos") or []}
        m["cap"] = eok(t.get("marketValue")); m["target"] = num((info.get("consensusInfo") or {}).get("priceTargetMean"))
    except Exception as e: print("skip 종목", code, e)
    try:
        f = get(f"{M}/{code}/finance/annual")["financeInfo"]
        years = sorted((t["key"], t["isConsensus"] == "Y") for t in f["trTitleList"])
        rows = {r["title"]: {k: num(v.get("value")) if v.get("value") not in ("-", "", None) else None for k, v in r["columns"].items()} for r in f["rowList"]}
        op = rows.get("영업이익", {}); have = [(k, e) for k, e in years if op.get(k) is not None]
        if have:
            k, est = have[-1]; prev = have[-2][0] if len(have) > 1 and int(have[-2][0][:4]) == int(k[:4]) - 1 else None
            m.update(y=k[:4], est=est, op=op[k], op0=op.get(prev) if prev else None, per=rows.get("PER", {}).get(k), eps=rows.get("EPS", {}).get(k))
        debt = [rows.get("부채비율", {}).get(k) for k, e in years if not e]; m["debt"] = next((x for x in reversed(debt) if x is not None), None)
    except Exception as e: print("skip 실적", code, e)
    try:
        px = [num(x["closePrice"]) for x in get(f"{M}/{code}/price", pageSize=60, page=1)]
        # 액면분할처럼 하루에 30% 넘게 달라진 날이 있으면 평균이 맞지 않아서 쓰지 않아요
        if len(px) >= 40 and all(abs(a / b - 1) < .31 for a, b in zip(px, px[1:])): m["ma"] = sum(px) / len(px)
    except Exception as e: print("skip 주가 흐름", code, e)
    return m


def sectors(f):
    """분야별 배분과 지금까지 확인된 투자·대출·살 예정 (억 원)."""
    def total(rows, c): return sum(x.get("amt") or 0 for x in rows if x.get("cat") == c)
    out = []
    for c in f["est"]["cats"]:
        r = {"n": c["n"], "v": c["v"], "buy": total(f["holds"], c["n"]), "loan": total(f["loans"], c["n"]), "plan": total(f["plan"]["stocks"], c["n"]), "next": c.get("next")}
        r["left"] = max(0, r["v"] - r["buy"] - r["loan"] - r["plan"]); out.append(r)
    return out


def won(v):
    j, r = divmod(round(v), 10000)
    return " ".join([f"{j:,}조"] * bool(j) + [f"{r:,}억"] * bool(r or not j))


def score(m, link, secs):
    """(묶음, 펀드 점수, 회사 점수, 이유들). 이유는 [종류, 점수, 글]. 종류: 사실·계획·추정"""
    F, C = [], []
    hold, plan, loan = (link.get(k) for k in ("hold", "plan", "loan"))
    if hold:
        sure = hold["state"] == "샀어요"
        F.append(["사실", 2 if sure else 1, f"국민성장펀드 쪽 돈이 {won(hold['amt'])} 원 들어갔어요" + (f" ({hold['amtS']})" if hold.get("amtS") else "") if sure else f"{won(hold['amt'])} 원 투자가 공시됐지만 납입은 확인하지 못했어요"])
    if plan: F.append(["계획", 1, f"{plan['d'][:4]}년 {int(plan['d'][5:7])}월 {won(plan['amt'])} 원을 살 예정이에요. 바뀔 수 있어요"])
    if loan: F.append(["사실", 1, f"주식을 산 것은 아니고 {won(loan['amt'])} 원을 빌려줬어요"])
    if secs:
        big = max(secs, key=lambda s: s["left"])
        if big["left"] >= ROOM: F.append(["계획", 1, f"{big['n']} 분야 배분 {won(big['v'])} 원 가운데 약 {won(round(big['left'], -3))} 원이 남은 것으로 보여요"])
        nxt = next((s for s in secs if s["next"]), None)
        if nxt: F.append(["계획", 1, f"내년 중점 분야예요: {nxt['next']}"])
    if m.get("m") == "KOSDAQ": F.append(["추정", 1, "코스닥이라 중소·중견기업 중심인 운용사 펀드가 살 가능성이 상대적으로 커요"])
    elif m.get("cap") and m["cap"] >= BIG and not (hold or plan): F.append(["추정", -1, "대기업은 주로 대출을 받아 와서, 펀드가 지분을 살 가능성은 상대적으로 작아요"])

    op, op0, debt, p, red = m.get("op"), m.get("op0"), m.get("debt"), m.get("p"), False
    if op is not None:
        when, kind = f"{m['y']}년 " + ("예상 " if m["est"] else ""), "추정" if m["est"] else "사실"
        amt = lambda v: ("−" if v < 0 else "") + won(abs(v))
        if op > 0: C.append([kind, 1, f"{when}영업이익이 {amt(op)} 원 흑자예요"])
        else: C.append([kind, -1, f"{when}영업이익이 {amt(op)} 원으로 " + ("적자예요" if op < 0 else "남는 것이 없어요")]); red = True
        if op0 is not None and op > 0:
            if op0 <= 0: C.append([kind, 1, "1년 전 적자에서 흑자로 바뀔 것으로 예상돼요" if m["est"] else "1년 전 적자에서 흑자로 바뀌었어요"])
            elif op > op0 * 1.1: C.append([kind, 1, f"영업이익이 1년 전" + (f"의 {op / op0:.1f}배로" if op > op0 * 3 else f"보다 {(op / op0 - 1) * 100:.0f}%") + (" 늘 것으로 예상돼요" if m["est"] else " 늘었어요")])
            elif op < op0 * .9: C.append([kind, -1, f"영업이익이 1년 전보다 {(1 - op / op0) * 100:.0f}% " + ("줄 것으로 예상돼요" if m["est"] else "줄었어요")])
    eps = m.get("eps")
    if p and eps and eps > 0:
        per = m["per_now"] = round(p / eps, 1)
        if per <= 15: C.append(["추정" if m["est"] else "사실", 1, f"PER {per:.1f}배로 이익에 비해 비싸지 않은 편이에요"])
        elif per > 50: C.append(["추정" if m["est"] else "사실", -1, f"PER {per:.0f}배로 이익에 비해 비싸요"])
    if p and m.get("ma"):
        g = (p / m["ma"] - 1) * 100
        if g > 0: C.append(["사실", 1, f"주가가 60일 평균보다 {g:.0f}% 높아요" if g >= 1 else "주가가 60일 평균보다 조금 높아요"])
        elif g < -10: C.append(["사실", -1, f"주가가 60일 평균보다 {-g:.0f}% 낮아 내림세예요"])
    if debt is not None and debt > 200: C.append(["사실", -2 if debt > 300 else -1, f"부채비율이 {debt:.0f}%로 높아요" + (". 방산은 미리 받은 계약금 때문에 높게 나오기도 해요" if any(s["n"] == "항공우주·방산" for s in secs) else "")])
    cheap = next((x for x in (hold, plan) if x and x.get("cost") and p and x["cost"] < p * .8), None)
    if cheap: C.append(["사실", -1, f"{cheap['cost']:,}원에 주식으로 바꿀 수 있는 투자자가 있어, 나중에 팔 물량이 나올 수 있어요"])
    fs, cs = sum(x[1] for x in F), sum(x[1] for x in C)
    g = "mid" if op is None else "bad" if red or cs <= -1 else "good" if fs >= 2 and cs >= 2 and (m.get("per_now") or 0) <= 50 else "mid"
    return g, fs, cs, F, C


def build(f, etfs):
    secs = sectors(f); by = {s["n"]: s for s in secs}; U = {}
    def add(code, cat, **k):
        u = U.setdefault(code, {"cats": [], "link": {}}); u["link"].update(k)
        if cat and cat not in u["cats"]: u["cats"].append(cat)
    for key, rows in (("hold", f["holds"]), ("plan", f["plan"]["stocks"]), ("loan", f["loans"])):
        for x in rows:
            if x.get("code"): add(x["code"], x.get("cat"), **{key: x})
    for c in f["est"]["cats"]:
        for x in (etfs.get(c.get("etf")) or {}).get("top", []): add(x["code"], c["n"])
    with ThreadPoolExecutor(12) as ex: ms = list(ex.map(metrics, U))
    rows = []
    for m in ms:
        u = U[m["code"]]
        if not m.get("p"): continue
        g, fs, cs, F, C = score(m, u["link"], [by[c] for c in u["cats"] if c in by])
        rows.append({"code": m["code"], "n": m["n"], "m": m["m"], "p": m["p"], "chg": m.get("chg"), "cats": u["cats"], "g": g, "f": fs, "c": cs, "F": F, "C": C, "link": [k for k in ("hold", "plan", "loan") if k in u["link"]],
                     "per": m.get("per_now"), "target": m.get("target"), "nofin": m.get("op") is None})
    rows.sort(key=lambda r: (-(r["f"] + r["c"]), -r["c"], r["n"]))
    return {"sectors": secs, "rows": rows}
