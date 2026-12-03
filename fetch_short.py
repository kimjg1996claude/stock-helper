"""주식도우미: 종목 하나의 공매도 잔고·공매도 거래량을 한국거래소(KRX)에서 가져와 JSON으로 저장합니다.
사용법: python fetch_short.py 005930 out.json
KRX 정보데이터시스템은 로그인해야 자료를 줘요. 환경변수 KRX_ID, KRX_PW (GitHub Secrets)가 필요해요.
공매도 잔고는 보고 의무 때문에 2거래일 늦게 공개돼요.
"""
import sys, os, json, pathlib, datetime as dt
import requests

code = sys.argv[1] if len(sys.argv) > 1 else "005930"
out = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else f"short_{code}.json")
KRX_ID, KRX_PW = os.getenv("KRX_ID"), os.getenv("KRX_PW")
if not (KRX_ID and KRX_PW):
    sys.exit("KRX_ID / KRX_PW 가 없어서 공매도 자료는 건너뛰어요")

BASE = "https://data.krx.co.kr"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
LOGIN_PAGE = BASE + "/contents/MDC/COMS/client/MDCCOMS001.cmd"
BAN = ("2023-11-06", "2025-03-30")  # 전 종목 공매도 금지 기간
cookie_file = out.parent / "krx_cookies.json"  # 같은 빌드에서 종목마다 다시 로그인하지 않도록 쿠키 재사용

s = requests.Session()
s.headers.update({"User-Agent": UA})


def login():
    s.cookies.clear()
    s.get(LOGIN_PAGE, timeout=15)
    s.get(BASE + "/contents/MDC/COMS/client/view/login.jsp?site=mdc", headers={"Referer": LOGIN_PAGE}, timeout=15)
    form = {"mbrNm": "", "telNo": "", "di": "", "certType": "", "mbrId": KRX_ID, "pw": KRX_PW}
    url = BASE + "/contents/MDC/COMS/client/MDCCOMS001D1.cmd"
    r = s.post(url, data=form, headers={"Referer": LOGIN_PAGE}, timeout=15).json()
    if r.get("_error_code") == "CD011":  # 다른 곳에 로그인돼 있음 → 그 세션을 끊고 로그인
        r = s.post(url, data={**form, "skipDup": "Y"}, headers={"Referer": LOGIN_PAGE}, timeout=15).json()
    if r.get("_error_code") != "CD001":
        sys.exit(f"KRX 로그인 실패: {r.get('_error_code')} {r.get('_error_message', '')}")
    try: cookie_file.write_text(json.dumps(s.cookies.get_dict()))
    except OSError: pass


def query(bld, **params):
    hdr = {"Referer": BASE + "/contents/MDC/MDI/outerLoader/index.cmd", "X-Requested-With": "XMLHttpRequest"}
    for attempt in range(2):
        r = s.post(BASE + "/comm/bldAttendant/getJsonData.cmd", data={"bld": bld, **params}, headers=hdr, timeout=20)
        if r.text.strip() != "LOGOUT" and r.status_code == 200:
            return r.json().get("OutBlock_1", [])
        login()
    sys.exit("KRX 자료 요청 실패 (로그인 후에도 LOGOUT)")


def isin(c):
    """종목코드 → KRX 표준코드(ISIN). 우선주는 보통주 코드에서 끝자리만 바뀌는 게 아니라서 KRX 종목 찾기로 확인해요."""
    for bld in ("dbms/comm/finder/finder_srtisu", "dbms/comm/finder/finder_stkisu"):
        try:
            r = s.post(BASE + "/comm/bldAttendant/getJsonData.cmd", data={"bld": bld, "mktsel": "ALL", "searchText": c, "typeNo": 0},
                       headers={"Referer": BASE + "/contents/MDC/MDI/outerLoader/index.cmd"}, timeout=15).json()
            for x in r.get("block1", []):
                if x.get("short_code") == c: return x["full_code"]
        except Exception: pass
    sys.exit(f"{c}: KRX 표준코드를 못 찾았어요")


def n(x, kind=int):
    x = str(x).replace(",", "").strip()
    try: return kind(x)
    except ValueError: return None


if cookie_file.exists():
    try: s.cookies.update(json.loads(cookie_file.read_text()))
    except Exception: pass

end = dt.date.today(); start = end - dt.timedelta(days=400)
p = {"isuCd": isin(code), "strtDd": start.strftime("%Y%m%d"), "endDd": end.strftime("%Y%m%d")}
rows = {}
# [33001] 개별종목 공매도 잔고: 잔고 수량·금액·상장주식 대비 비율
for r in query("dbms/MDC/STAT/srt/MDCSTAT30502", **p):
    d = str(r.get("RPT_DUTY_OCCR_DD", "")).replace("/", "-")
    if len(d) == 10 and n(r.get("BAL_QTY")) is not None:
        rows.setdefault(d, {"d": d}).update(bq=n(r["BAL_QTY"]), ba=n(r.get("BAL_AMT")), br=n(r.get("BAL_RTO"), float), ls=n(r.get("LIST_SHRS")))
# [31001] 개별종목 공매도 종합정보: 그날 공매도로 판 수량·금액
for r in query("dbms/MDC/STAT/srt/MDCSTAT30001", **p):
    d = str(r.get("TRD_DD", "")).replace("/", "-")
    if len(d) == 10 and n(r.get("CVSRTSELL_TRDVOL")) is not None:
        rows.setdefault(d, {"d": d}).update(sv=n(r["CVSRTSELL_TRDVOL"]), sa=n(r.get("CVSRTSELL_TRDVAL")))

rows = sorted(rows.values(), key=lambda r: r["d"])
if not rows:
    sys.exit("공매도 자료가 비어 있어요 (상장 직후이거나 공매도 대상이 아닌 종목일 수 있어요)")
bal = [r for r in rows if r.get("bq") is not None]
res = {"asOf": bal[-1]["d"] if bal else None, "rows": rows, "ban": BAN,
       "fetchedAt": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST")}
json.dump(res, open(out, "w"), ensure_ascii=False)
print("saved", out, len(rows), "rows, balance as of", res["asOf"])
