"""관심종목의 실적 발표·배당·주주총회 일정을 모아 calendar.json 으로 저장합니다.
사용법: python fetch_calendar.py site/data/list.json site/data/calendar.json
네이버 증권의 종목별 공시(한국거래소 공시)를 읽어요.
- 실적: 영업(잠정)실적 공시가 나온 날(지난 일정), 실적을 다루는 기업설명회(IR) 안내 공시의 날짜(확정)
- 배당: 현금ㆍ현물배당 결정과 배당 기준일 결정 공시의 배당기준일 → 배당락일(기준일 전 거래일), 배당금 지급일
- 주주총회: 주주총회소집결의 공시의 날짜와 시간
아직 공시가 안 나온 일정은 작년 같은 때의 공시 날짜로 '예상'을 만들어요(실적은 법정 제출 기한도 써요).
"""
import sys, re, json, html, datetime as dt, requests
from concurrent.futures import ThreadPoolExecutor

H = {"User-Agent": "Mozilla/5.0"}
B = "https://m.stock.naver.com/api/stock"
KST = dt.timezone(dt.timedelta(hours=9))
TODAY = dt.datetime.now(KST).date()
BACK = TODAY - dt.timedelta(days=430)       # 작년 같은 때 공시까지 읽어요 (예상 일정용)
SHOW_FROM = TODAY - dt.timedelta(days=75)   # 화면에는 지난 약 2달 반부터
SHOW_TO = TODAY + dt.timedelta(days=370)    # 앞으로 1년까지
D = lambda s: dt.date.fromisoformat(s)

try:
    import holidays
    HOL = set(holidays.KR(years=range(TODAY.year - 1, TODAY.year + 3)))
except Exception:  # holidays 가 없으면 주말만 빼요
    HOL = set()


def trading(d):
    """한국거래소 거래일인지 (주말·공휴일·연말 휴장일 12월 31일 제외)."""
    return d.weekday() < 5 and d not in HOL and not (d.month == 12 and d.day == 31)


def prev_trading(d):
    d -= dt.timedelta(days=1)
    while not trading(d): d -= dt.timedelta(days=1)
    return d


def ex_date(record):
    """배당락일: 기준일(휴장일이면 그 전 마지막 거래일)의 전 거래일. 주식은 산 날 + 2거래일에 내 것이 돼서
    기준일 전전 거래일까지 사야 배당을 받아요. 그다음 날이 배당락일이에요."""
    last = record if trading(record) else prev_trading(record)
    return prev_trading(last)


def base_code(code):
    """우선주(코드 끝이 0이 아님)는 공시를 보통주 코드로 내요."""
    return code if code.endswith("0") else code[:5] + "0"


def disclosures(code):
    out, page = [], 1
    while page <= 12:
        try:
            rows = requests.get(f"{B}/{code}/disclosure", params={"pageSize": 100, "page": page}, headers=H, timeout=15).json()
        except Exception as e:
            print("skip list", code, page, e); break
        if not isinstance(rows, list) or not rows: break
        out += rows
        if len(rows) < 100 or rows[-1].get("datetime", "")[:10] < BACK.isoformat(): break
        page += 1
    return [r for r in out if r.get("datetime", "")[:10] >= BACK.isoformat() and "자회사의 주요경영사항" not in r.get("title", "")]


def body(code, did):
    """공시 본문 HTML을 '칸 | 칸' 형태의 글자로 바꿔요."""
    j = requests.get(f"{B}/{code}/disclosure/{did}", headers=H, timeout=15).json()
    c = (j.get("disclosure") or {}).get("contents") or ""
    c = re.sub(r"<br\s*/?>", " ", c); c = re.sub(r"</tr>", "\n", c); c = re.sub(r"</t[dh]>", " | ", c)
    c = html.unescape(re.sub(r"<[^>]+>", "", c))
    return "\n".join(re.sub(r"\s+", " ", l).strip() for l in c.split("\n") if l.strip())


DATE = r"(\d{4}[-.]\d{2}[-.]\d{2})"
def find(pat, txt, flags=re.S):
    m = re.search(pat, txt, flags)
    return m.group(1).strip() if m else None
def fdate(pat, txt):
    s = find(pat + r"\s*\|?\s*" + DATE, txt)
    try: return D(s.replace(".", "-")) if s else None
    except ValueError: return None


KIND = [  # (종류, 제목 패턴, 본문 필요)
    ("div", r"배당\s*결정", True),
    ("rec", r"주주명부\s*폐쇄|기준일\s*(설정|결정)", True),
    ("exd", r"배당락", True),
    ("agm", r"주주총회\s*소집", True),
    ("agmr", r"주주총회\s*결과", False),
    ("earn", r"\(잠정\)\s*실적|잠정실적|손익구조", False),
    ("ir", r"기업설명회", True),
]


def kind_of(title):
    for k, pat, _ in KIND:
        if re.search(pat, title): return k
    return None


def collect(code):
    """보통주 코드 하나의 공시에서 일정 재료를 모아요."""
    rows = sorted(disclosures(code), key=lambda r: r["datetime"])  # 오래된 것부터 → 정정 공시가 나중에 덮어써요
    items = []
    for r in rows:
        k = kind_of(r.get("title", ""))
        if not k: continue
        it = {"k": k, "at": D(r["datetime"][:10]), "title": r["title"], "fix": "정정" in r["title"]}
        need = next(n for kk, _, n in KIND if kk == k)
        if k == "ir" and it["at"] < SHOW_FROM - dt.timedelta(days=30): need = False  # 지난 IR은 안 봐요
        if need:
            try: it["txt"] = body(code, r["disclosureId"])
            except Exception as e: print("skip body", code, r["disclosureId"], e); continue
        items.append(it)
    return items


def amount(txt, pref):
    m = re.search(r"1주당\s*배당금\(원\)[^\n]*\|\s*(?:보통주식\s*\|\s*)?([\d,]+|-)\s*\|\s*(?:종류주식\s*\|\s*([\d,]+|-))?", txt)
    if not m: return None
    v = (m.group(2) if pref else m.group(1)) or m.group(1)
    try: return int(v.replace(",", ""))
    except ValueError: return None


def build(stock, items):
    code, name, pref = stock["code"], stock["name"], stock["code"] != base_code(stock["code"])
    ev, divs, agms, earns, irs = [], {}, {}, [], []
    ex_fix = []  # 배당락 기준가격 안내의 실제 배당락일
    for it in items:
        k, t = it["k"], it.get("txt", "")
        if k in ("div", "rec"):
            if k == "rec" and "배당" not in it["title"] and "배당" not in (find(r"목적\s*\|\s*([^|\n]+)", t) or ""): continue
            rd = fdate(r"배당기준일", t) if k == "div" else fdate(r"기준일\)?", t)
            if not rd: continue
            x = divs.setdefault(rd, {"record": rd})
            x["kind"] = find(r"배당구분\s*\|\s*([^|\n]+)", t) or x.get("kind")
            if k == "div":
                x["amt"] = amount(t, pref) or x.get("amt"); x["decided"] = it["at"]
                x["pay"] = fdate(r"지급\s*예정일자?", t) or x.get("pay")
        elif k == "exd":
            d = fdate(r"적용일", t)
            if d: ex_fix.append(d)
        elif k == "agm":
            d = fdate(r"일시", t)
            if not d: continue
            kind = find(r"구분\s*\|\s*([^|\n]*주주총회)", t) or "주주총회"
            tm = find(r"일시\s*\|\s*\d{4}[-.]\d{2}[-.]\d{2}\s*\|\s*(\d{1,2}\s*:\s*\d{2})", t)
            tm = re.sub(r"\s+", "", tm) if tm else None
            agms[(kind, d.year, d.month if "임시" in kind else 0)] = {"d": d, "kind": kind, "time": tm, "at": it["at"]}
        elif k == "agmr":
            agms.setdefault(("정기주주총회" if "정기" in it["title"] else "임시주주총회", it["at"].year, 0 if "정기" in it["title"] else it["at"].month),
                            {"d": it["at"], "kind": "정기주주총회" if "정기" in it["title"] else "임시주주총회", "time": None, "at": it["at"]})
        elif k == "earn":
            if not earns or (it["at"] - earns[-1]).days > 20: earns.append(it["at"])
        elif k == "ir":
            d = fdate(r"일시", t)
            # 아직 안 열린, 분기·연간 실적을 다루는 설명회만 (지난 설명회는 실적 공시와 같은 날이라 겹쳐요)
            if not d or d < TODAY or not re.search(r"(분기|반기|연간|결산|\d{4}\s*년|\dQ)[^|\n]{0,20}(경영\s*)?실적|[Ee]arnings", t): continue
            tm = find(r"일시\s*\|\s*\d{4}[-.]\d{2}[-.]\d{2}\s*\|\s*(\d{1,2}\s*:\s*\d{2})", t)
            tm = tm.replace(" ", "") if tm else None
            irs.append((d, (tm + " · " if tm else "") + f"기업설명회 안내 공시 {it['at']}"))

    def add(d, t, title, detail, est=False):
        if SHOW_FROM <= d <= SHOW_TO:
            ev.append({"d": d, "t": t, "title": title, "detail": detail, **({"est": True} if est else {})})

    # 실적: 지난 발표일, 앞으로 열릴 실적 설명회, 그리고 1년 전 같은 분기 발표일로 예상
    for e in earns: add(e, "earn", "실적 발표", "영업(잠정)실적 공시")
    for d, det in irs: add(d, "earn", "실적 설명회", det)
    for e in earns:
        n = e + dt.timedelta(days=364)  # 같은 요일
        if n > TODAY and not any(abs((x["d"] - n).days) <= 40 for x in ev if x["t"] == "earn") and not any(abs((x - n).days) <= 40 for x in earns):
            add(n, "earn", "실적 발표 예상", f"1년 전 발표일({e}) 기준", True)
    if not earns:  # 잠정실적을 내지 않는 회사: 다음 법정 제출 기한
        y = TODAY.year
        dl = [(dt.date(y, 3, 31), "사업보고서"), (dt.date(y, 5, 15), "1분기 보고서"), (dt.date(y, 8, 14), "반기 보고서"),
              (dt.date(y, 11, 14), "3분기 보고서"), (dt.date(y + 1, 3, 31), "사업보고서")]
        d, nm = next(x for x in dl if x[0] > TODAY)
        add(d, "earn", "실적 공개 기한", f"{nm} 법정 제출 기한 (보통 이날까지 실적이 나와요)", True)

    # 배당: 배당락일(살 수 있는 마지막 날의 다음 거래일), 지급일
    def div_events(x, est=False, base=None):
        ex = ex_date(x["record"])
        if not est:  # 거래소 '배당락 기준가격 안내'가 있으면 그 날짜가 정답
            ex = next((f for f in ex_fix if 0 <= (x["record"] - f).days <= 7), ex)
        amt = f"1주당 {x['amt']:,}원" if x.get("amt") else "배당금 미정"
        kind = (x.get("kind") or "배당").strip()
        buy = prev_trading(ex)
        if est:
            add(ex, "div", "배당락 예상", f"1년 전 {kind} 기준일({base}) 기준" + (f" · 그때 {amt}" if x.get("amt") else ""), True)
        else:
            add(ex, "div", "배당락", f"{kind} · {amt} · 기준일 {x['record']} · {buy}까지 사야 받아요")
            if x.get("pay"): add(x["pay"], "pay", "배당금 지급", f"{kind} · {amt}")
    for x in divs.values(): div_events(x)
    for x in divs.values():
        n = x["record"].replace(year=x["record"].year + 1) if not (x["record"].month == 2 and x["record"].day == 29) else x["record"] + dt.timedelta(days=365)
        if n > TODAY and not any(abs((y["record"] - n).days) <= 45 for y in divs.values()):
            div_events({**x, "record": n}, True, x["record"])

    # 주주총회
    for a in agms.values():
        add(a["d"], "agm", a["kind"], f"{a['time'] + ' · ' if a.get('time') else ''}{'소집 공시 ' + str(a['at']) if a['at'] < a['d'] else '결과 공시'}")
    for a in agms.values():
        if "정기" not in a["kind"]: continue
        n = a["d"] + dt.timedelta(days=364)
        if n > TODAY and not any(abs((b["d"] - n).days) <= 60 for b in agms.values()):
            add(n, "agm", "정기주주총회 예상", f"1년 전 주총일({a['d']}) 기준", True)

    # 같은 날 같은 일정은 하나만
    seen, out = set(), []
    for e in sorted(ev, key=lambda e: (e["d"], e.get("est", False))):
        key = (e["d"], e["t"], e["title"])
        if key in seen: continue
        seen.add(key); out.append({**e, "d": e["d"].isoformat(), "code": code, "name": name})
    return out


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "site/data/list.json"
    dst = sys.argv[2] if len(sys.argv) > 2 else "calendar.json"
    stocks = [{"code": x["code"], "name": x["name"]} for x in json.load(open(src))]
    bases = sorted({base_code(s["code"]) for s in stocks})
    with ThreadPoolExecutor(6) as ex:
        got = dict(zip(bases, ex.map(collect, bases)))
    events = []
    for s in stocks:
        try: e = build(s, got.get(base_code(s["code"])) or []); events += e; print("cal", s["code"], s["name"], len(e))
        except Exception as e: print("skip", s["code"], e)
    events.sort(key=lambda e: (e["d"], e["name"]))
    res = {"updatedAt": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "today": TODAY.isoformat(),
           "source": "네이버 증권 종목 공시(한국거래소)", "stocks": stocks, "events": events}
    if not events: sys.exit("일정을 하나도 못 만들었어요")
    json.dump(res, open(dst, "w"), ensure_ascii=False, separators=(",", ":"))
