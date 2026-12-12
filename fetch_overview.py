"""회사 개요: 리포트 맨 위 '회사 한눈에' 카드에 쓸 기본 정보를 모읍니다.
사용법: python fetch_overview.py 005930 out.json
데이터: 네이버 증권 기업정보(와이즈리포트, FnGuide 제공) 기업현황·기업개요 페이지
- 사업 소개, 시장·업종(WICS), 발행주식수, 유동비율, 주요주주, 주요제품 매출구성, 설립일·상장일, 직원 수
- 우선주는 와이즈리포트가 보통주 기준으로만 보여줘요. 그래서 우선주 주식수는 네이버의 우선주 시가총액 ÷ 종가로
  어림해요(리포트 화면에서 한국거래소 공매도 자료의 상장주식수가 있으면 그 값으로 바꿔요).
1일 평균 거래량은 리포트 화면에서 일별 시세(series)로 직접 계산해요.
"""
import sys, re, json, html, time, datetime as dt
import requests

code = sys.argv[1] if len(sys.argv) > 1 else "005930"
out = sys.argv[2] if len(sys.argv) > 2 else f"overview_{code}.json"
H = {"User-Agent": "Mozilla/5.0"}
WR = "https://navercomp.wisereport.co.kr/v2/company/{page}.aspx?cmp_cd={code}"
PREF = re.compile(r"\d?우[A-Z]?$")


def fetch(url, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, headers=H, timeout=20)
            if r.status_code == 200 and len(r.text) > 5000: return r.text
        except requests.RequestException: pass
        time.sleep(1 + i)
    return ""


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def num(s, kind=int):
    s = str(s or "").replace(",", "").strip()
    try: return kind(s)
    except ValueError: return None


def won(s):  # "1,049조 4,070억" → 억원
    s = str(s or "").replace(",", "")
    jo = re.search(r"([\d.]+)\s*조", s); eok = re.search(r"([\d.]+)\s*억", s)
    v = (float(jo.group(1)) * 10000 if jo else 0) + (float(eok.group(1)) if eok else 0)
    return v or None


integ = requests.get(f"https://m.stock.naver.com/api/stock/{code}/integration", headers=H, timeout=15).json()
name = integ["stockName"]; info = {i["code"]: i["value"] for i in integ["totalInfos"]}
is_pref = bool(PREF.search(name))
res = {"code": code, "name": name, "pref": is_pref, "src": "네이버 증권 기업정보(FnGuide)"}

# ── 기업현황 페이지: 업종, 발행주식수/유동비율, 주요주주, 사업 소개
p1 = fetch(WR.format(page="c1010001", code=code))
if p1:
    m = re.search(r"<dt[^>]*>\s*(KOSPI|KOSDAQ|KONEX)\s*:\s*([^<]+)</dt>", p1)
    if m:
        res["market"] = {"KOSPI": "코스피", "KOSDAQ": "코스닥", "KONEX": "코넥스"}[m.group(1)]
        res["krxSector"] = re.sub(r"^(코스피|코스닥|코넥스)\s*", "", m.group(2).strip())
    m = re.search(r"WICS\s*:\s*([^<]+)</dt>", p1)
    if m: res["wics"] = m.group(1).strip()
    m = re.search(r"발행주식수/유동비율</th>\s*<td[^>]*>\s*([\d,]+)주\s*/\s*([\d.]+)%", p1)
    if m: res["sharesCommon"], res["floatPct"] = num(m.group(1)), num(m.group(2), float)
    m = re.search(r"시세 및 주주현황.*?\[기준:([\d.]+)\]", text(p1))
    if m: res["asOf"] = m.group(1).replace(".", "-")
    # 주요주주 (보통주 기준). 자사주는 따로 빼서 보여줘요.
    tb = re.search(r"주요주주명, 보유주식수.*?<tbody>(.*?)</tbody>", p1, re.S)
    holders = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tb.group(1) if tb else "", re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if len(tds) < 3: continue
        nm = re.search(r'title="([^"]+)"', tr); nm = html.unescape(nm.group(1)) if nm else text(tds[0])
        sh, pct = num(text(tds[1])), num(text(tds[2]), float)
        if pct is not None: holders.append({"name": nm, "shares": sh, "pct": pct})
    res["holders"] = holders
    cm = re.search(r'<ul class="dot_cmp">(.*?)</ul>', p1, re.S)
    if cm:
        res["about"] = [text(x) for x in re.findall(r"<li[^>]*>(.*?)</li>", cm.group(1), re.S) if text(x)]
        m = re.search(r"기업개요</span></h5>.*?\[기준:([\d.]+)\]", p1, re.S)
        if m: res["aboutAsOf"] = m.group(1).replace(".", "-")

# ── 기업개요 페이지: 설립일·상장일, 직원 수, 보통/우선 주식수, 주요제품 매출구성
p2 = fetch(WR.format(page="c1020001", code=code))
if p2:
    t2 = text(p2)
    m = re.search(r"설립일\s*([\d/]+)\s*\(상장일:\s*([\d/]+)\)", t2)
    if m: res["founded"], res["listed"] = m.group(1).replace("/", "-"), m.group(2).replace("/", "-")
    m = re.search(r"종업원수\s*([\d,]+)\s*\((\d{4}/\d{2})\)", t2)
    if m: res["employees"], res["employeesAsOf"] = num(m.group(1)), m.group(2).replace("/", "-")
    m = re.search(r"발행주식수\(보통/우선\)\s*([\d,]+)\s*주\s*/\s*([\d,]+)\s*주", t2)
    if m: res["sharesCommon"], res["sharesPrefAll"] = res.get("sharesCommon") or num(m.group(1)), num(m.group(2))
    m = re.search(r"계열\s*(\S+)\s*종업원수", t2)
    if m and m.group(1) not in ("-",): res["group"] = m.group(1)
    tb = re.search(r'id="cTB203".*?<tbody>(.*?)</tbody>', p2, re.S)
    mix = []
    for nm, v in re.findall(r'<th[^>]*title="([^"]+)"[^>]*>.*?</th>\s*<td[^>]*>\s*([-\d.]+)\s*</td>', tb.group(1) if tb else "", re.S):
        mix.append({"name": html.unescape(nm).strip(), "pct": float(v)})
    if mix:
        res["mix"] = mix
        m = re.search(r"주요제품 매출구성\((\d{4})\s*/\s*(\d{2})\)", t2)
        if m: res["mixAsOf"] = f"{m.group(1)}-{m.group(2)}"

# ── 이 종목(보통주/우선주)의 주식수
cap = won(info.get("marketValue"))  # 억원
try: close = num(requests.get(f"https://m.stock.naver.com/api/stock/{code}/basic", headers=H, timeout=15).json().get("closePrice"))
except Exception: close = None
if is_pref:
    if res.get("sharesPrefAll") and cap and close and abs(res["sharesPrefAll"] * close / 1e8 - cap) / cap < 0.01:
        res["shares"], res["sharesHow"] = res["sharesPrefAll"], "exact"  # 우선주가 한 종류뿐이면 딱 맞아요
    elif cap and close:
        res["shares"], res["sharesHow"] = round(cap * 1e8 / close), "approx"
else:
    res["shares"], res["sharesHow"] = res.get("sharesCommon"), "exact"
res["cap"] = cap
res["fetchedAt"] = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST")

if not (res.get("shares") or res.get("about")):
    sys.exit(f"{code}: 회사 개요를 못 가져왔어요")
json.dump(res, open(out, "w"), ensure_ascii=False, indent=1)
print("saved", out, name, res.get("shares"), res.get("floatPct"), len(res.get("holders", [])), "holders")
