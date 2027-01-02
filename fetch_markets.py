"""시장지표(국내·미국 주가지수, 유가·금, VIX)를 모아 markets.json 으로 저장합니다.
사용법: python fetch_markets.py markets.json
네이버 증권을 써요.
- 코스피·코스닥: 국내 지수 (m.stock.naver.com/api/index)
- 나스닥·S&P500·VIX: 해외 지수 (api.stock.naver.com/index)
- WTI 유가: 미국 에너지정보청(EIA) 현물 가격 (eia_prices.py). 며칠 늦게 올라와서 5분 새로 고침에는 없어요
- 국내 금: 시장지표 (m.stock.naver.com/front-api/marketIndex). 국제 금 선물은 네이버가 로그인해야 과거 시세를 줘서 바꿨어요
- VKOSPI(코스피200 변동성지수, 한국판 공포지수): 네이버에 없어서 한국거래소 정보데이터시스템(data.krx.co.kr)에서 받아요.
  로그인 없이 먼저 요청하고, 거래소가 로그인을 요구할 때만 환경변수 KRX_ID, KRX_PW (GitHub Secrets)로 로그인해요.
항목마다
- now: 지금 값, 전일 대비(크기·%), 그 시장의 거래일 d, 한국 시간 at
- series: 최근 약 1년 치 하루 종가 [날짜, 값] (그 시장의 현지 날짜)
"""
import sys, os, json, datetime as dt, requests
from eia_prices import eia_series

H = {"User-Agent": "Mozilla/5.0"}
KST = dt.timezone(dt.timedelta(hours=9))
MI = "https://m.stock.naver.com/front-api/marketIndex"
# 키, 종류, 네이버 코드, 이름, 묶음, 단위
ITEMS = [
    ("KOSPI", "kr", "KOSPI", "코스피", "한국 증시", ""),
    ("KOSDAQ", "kr", "KOSDAQ", "코스닥", "한국 증시", ""),
    ("NASDAQ", "world", ".IXIC", "나스닥", "미국 증시", ""),
    ("SP500", "world", ".INX", "S&P 500", "미국 증시", ""),
    ("WTI", "eia", "WTI", "WTI 유가(현물)", "원자재", "달러/배럴"),
    ("GOLD", "metals", "M04020000", "국내 금", "원자재", "원/g"),
    ("VIX", "world", ".VIX", "VIX 공포지수", "변동성", ""),
]
# 자료를 바꾼 항목의 출처 표시. 화면은 live.json 과 markets.json 의 출처가 같을 때만 지금 값을 써요 (달러와 원이 섞이지 않게)
SRC = {"WTI": "EIA", "GOLD": "M04020000"}
VKOSPI_NAME = "코스피 200 변동성지수"
num = lambda s: float(str(s).replace(",", "")) if s not in (None, "", "-") else None
since = (dt.datetime.now(KST) - dt.timedelta(days=372)).strftime("%Y-%m-%d")


def stamp(s):
    """한국 시간 'YYYY-MM-DD HH:MM' (미국 시장도 한국 시간으로 맞춰요)."""
    try: return dt.datetime.fromisoformat(s).astimezone(KST).strftime("%Y-%m-%d %H:%M")
    except Exception: return (s or "")[:16].replace("T", " ")


def falling(r):
    t = r.get("compareToPreviousPrice") or r.get("fluctuationsType") or {}
    return t.get("name") == "FALLING" or str(t.get("code")) in ("4", "5")


def urls(kind, code):
    if kind == "kr": return f"https://m.stock.naver.com/api/index/{code}/basic", f"https://m.stock.naver.com/api/index/{code}/price", {}
    if kind == "world": return f"https://api.stock.naver.com/index/{code}/basic", f"https://api.stock.naver.com/index/{code}/price", {}
    return f"{MI}/productDetail", f"{MI}/prices", {"category": kind, "reutersCode": code}


def now_value(kind, code):
    """지금 값 한 개."""
    u, _, q = urls(kind, code)
    r = requests.get(u, params=q, headers=H, timeout=10).json()
    if "result" in r and isinstance(r["result"], dict): r = r["result"]
    p = num(r.get("closePrice"))
    # 네이버는 등락 '크기'만 줄 때가 있어서 방향은 따로 맞춰요
    d = num(r.get("compareToPreviousClosePrice") if "compareToPreviousClosePrice" in r else r.get("fluctuations"))
    pct = num(r.get("fluctuationsRatio"))
    if falling(r):
        d = -abs(d) if d is not None else d; pct = -abs(pct) if pct is not None else pct
    if pct is None and p and d is not None and p - d: pct = round(d / (p - d) * 100, 2)
    t = r.get("localTradedAt") or ""
    return {"price": p, "chg": d, "pct": pct, "d": t[:10], "at": stamp(t), "open": r.get("marketStatus") == "OPEN"}


def series(kind, code):
    if kind == "eia":
        try: return eia_series(code, since)
        except Exception as e: print("skip series", code, e); return []
    _, u, q = urls(kind, code)
    pts, page = {}, 1
    while page <= 10:  # 한 번에 60일 치까지 받아요. 1년이면 5번쯤
        try:
            j = requests.get(u, params={**q, "page": page, "pageSize": 60}, headers=H, timeout=10).json()
            rows = j.get("result") if isinstance(j, dict) else j
            rows = rows if isinstance(rows, list) else []
        except Exception as e:
            print("skip series", code, page, e); break
        for r in rows:
            d, v = (r.get("localTradedAt") or "")[:10], num(r.get("closePrice"))
            if d >= since and v: pts.setdefault(d, v)  # 최신 줄이 먼저 와요
        if len(rows) < 60 or (rows[-1].get("localTradedAt") or "") < since: break
        page += 1
    return sorted([d, v] for d, v in pts.items())


# ---- VKOSPI: 한국거래소 정보데이터시스템 (로그인 필요) ----
KRX = "https://data.krx.co.kr"
KRX_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
KRX_REF = KRX + "/contents/MDC/MDI/outerLoader/index.cmd"


def krx_session():
    """fetch_short.py 와 같은 방법으로 로그인한 세션."""
    kid, kpw = os.getenv("KRX_ID"), os.getenv("KRX_PW")
    if not (kid and kpw): return None
    s = requests.Session(); s.headers.update({"User-Agent": KRX_UA})
    page = KRX + "/contents/MDC/COMS/client/MDCCOMS001.cmd"
    s.get(page, timeout=15)
    s.get(KRX + "/contents/MDC/COMS/client/view/login.jsp?site=mdc", headers={"Referer": page}, timeout=15)
    form = {"mbrNm": "", "telNo": "", "di": "", "certType": "", "mbrId": kid, "pw": kpw}
    url = KRX + "/contents/MDC/COMS/client/MDCCOMS001D1.cmd"
    r = s.post(url, data=form, headers={"Referer": page}, timeout=15).json()
    if r.get("_error_code") == "CD011":  # 다른 곳에 로그인돼 있음 → 그 세션을 끊고 로그인
        r = s.post(url, data={**form, "skipDup": "Y"}, headers={"Referer": page}, timeout=15).json()
    if r.get("_error_code") != "CD001": raise RuntimeError(f"KRX 로그인 실패: {r.get('_error_code')} {r.get('_error_message', '')}")
    return s


class KrxLogout(RuntimeError): pass


def krx_json(s, data):
    r = s.post(KRX + "/comm/bldAttendant/getJsonData.cmd", data=data, headers={"Referer": KRX_REF, "X-Requested-With": "XMLHttpRequest"}, timeout=20)
    if r.text.strip() == "LOGOUT": raise KrxLogout("KRX가 로그인을 요구해요")
    return r.json()


def vkospi_code(s):
    """'파생 및 기타지수' 찾기(옵션지수)에서 '코스피 200 변동성지수'의 (지수 묶음, 지수 번호)를 찾아요. 지금은 ('1', '300')."""
    try:
        rows = krx_json(s, {"bld": "dbms/comm/finder/finder_drvetcidx", "mktsel": "0202", "searchText": "", "locale": "ko_KR"}).get("output", [])
        for x in rows:
            if (x.get("codeName") or "").replace(" ", "") == VKOSPI_NAME.replace(" ", ""): return str(x["full_code"]), str(x["short_code"])
    except KrxLogout: raise
    except Exception as e: print("VKOSPI 지수 찾기 실패, 알려진 번호로 받아요", e)
    return "1", "300"


def vkospi():
    """로그인 없이 먼저 받아 보고, 거래소가 로그인을 요구할 때만 로그인해서 다시 받아요."""
    s = requests.Session(); s.headers.update({"User-Agent": KRX_UA})
    try: return vkospi_rows(s)
    except KrxLogout:
        s = krx_session()
        if s is None: print("skip VKOSPI (KRX_ID / KRX_PW 없음)"); return None
        return vkospi_rows(s)


def vkospi_rows(s):
    grp, idx = vkospi_code(s)
    today = dt.datetime.now(KST)
    # 파생 및 기타지수 > 개별지수 시세 추이 (MDCSTAT01201)
    q = {"bld": "dbms/MDC/STAT/standard/MDCSTAT01201", "locale": "ko_KR", "indTpCd": grp, "idxIndCd": idx, "idxCd": grp, "idxCd2": idx,
         "strtDd": since.replace("-", ""), "endDd": today.strftime("%Y%m%d"), "share": "1", "money": "1", "csvxls_isNo": "false"}
    rows = krx_json(s, q).get("output") or []
    if not rows:  # 두 번호의 자리가 바뀌어 있을 때를 대비해 한 번 더
        rows = krx_json(s, {**q, "indTpCd": idx, "idxIndCd": grp, "idxCd": idx, "idxCd2": grp}).get("output") or []
    S = []
    for r in rows:
        d, v = str(r.get("TRD_DD") or "").replace("/", "-"), num(r.get("CLSPRC_IDX"))
        if len(d) == 10 and v: S.append([d, v])
    S.sort()
    if len(S) < 2: raise RuntimeError("KRX VKOSPI 자료가 비어 있어요")
    chg = round(S[-1][1] - S[-2][1], 2)
    return {"name": "VKOSPI 공포지수", "group": "변동성", "unit": "", "series": S, "price": S[-1][1], "chg": chg,
            "pct": round(chg / S[-2][1] * 100, 2), "d": S[-1][0], "at": S[-1][0] + " 15:45", "open": False}


def live_markets():
    """fetch_live.py 가 5분마다 쓰는 지금 값."""
    out = {}
    for k, kind, code, *_ in ITEMS:
        if kind == "eia": continue  # 하루 자료만 있어요
        try: out[k] = now_value(kind, code)
        except Exception as e: print("no live", k, e)
        else:
            if k in SRC: out[k]["src"] = SRC[k]
    return out


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "markets.json"
    res = {"updatedAt": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "source": "네이버 증권", "items": {}}
    for k, kind, code, name, group, unit in ITEMS:
        x = {"name": name, "group": group, "unit": unit, "series": series(kind, code)}
        if k in SRC: x["src"] = SRC[k]
        try:
            if kind != "eia": x.update(now_value(kind, code))
        except Exception as e: print("skip now", k, e)
        S = x["series"]
        if x.get("price") is None and S:  # 지금 값을 못 받으면 마지막 일별 값으로
            x.update(price=S[-1][1], d=S[-1][0], at=S[-1][0])
            if len(S) > 1: x["chg"] = round(S[-1][1] - S[-2][1], 4); x["pct"] = round(x["chg"] / S[-2][1] * 100, 2)
        if x.get("price") is None: print("skip", k, "(자료 없음)"); continue
        res["items"][k] = x
        print("market", k, x["price"], x.get("chg"), x.get("pct"), len(S), "일")
    try:  # VKOSPI 는 하루 한 번(오후 6시)만 받아요. 장중 5분 새로 고침에는 없어요
        x = vkospi()
        if x: res["items"]["VKOSPI"] = x; print("market VKOSPI", x["price"], x["chg"], x["pct"], len(x["series"]), "일")
    except Exception as e: print("skip VKOSPI", e)
    if not res["items"]: sys.exit("시장지표 자료를 하나도 못 받았어요")
    json.dump(res, open(out, "w"), ensure_ascii=False, separators=(",", ":"))
