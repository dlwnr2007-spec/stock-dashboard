"""경제지표 일정(네이버 증권 API) + 국내·미국 주요 기업 실적발표 일정(yfinance) 수집.
결과: data/calendar.js (window.CALENDAR, window.EARNINGS_KR, window.EARNINGS_US)"""
import datetime
import json
import pathlib
import re
import urllib.request
import yfinance as yf

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/calendar.js"
KST = datetime.timezone(datetime.timedelta(hours=9))
HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://stock.naver.com/",
}
ECON_URL = (
    "https://stock.naver.com/api/securityService/economic/indicator/nations/upcoming"
    "?limit=30&nationTypeList=USA&nationTypeList=KOR"
)

# 국내 주요 기업 (시총 상위 + 보유/관심 핵심주)
KR_EARNINGS_WATCH = [
    ("삼성전자", "005930.KS"), ("SK하이닉스", "000660.KS"), ("현대차", "005380.KS"),
    ("기아", "000270.KS"), ("LG에너지솔루션", "373220.KS"), ("삼성바이오로직스", "207940.KS"),
    ("셀트리온", "068270.KS"), ("NAVER", "035420.KS"), ("카카오", "035720.KS"),
    ("KB금융", "105560.KS"), ("신한지주", "055550.KS"), ("POSCO홀딩스", "005490.KS"),
    ("한화에어로스페이스", "012450.KS"), ("두산에너빌리티", "034020.KS"),
    ("HD현대일렉트릭", "267260.KS"), ("삼성SDI", "006400.KS"),
    ("현대모비스", "012330.KS"), ("알테오젠", "196170.KQ"), ("에코프로비엠", "247540.KQ"),
]

# 미국 주요 기업 (M7 + 반도체·AI·전력·코인 대표주)
US_EARNINGS_WATCH = [
    ("애플", "AAPL"), ("마이크로소프트", "MSFT"), ("알파벳", "GOOGL"), ("아마존", "AMZN"),
    ("엔비디아", "NVDA"), ("메타", "META"), ("테슬라", "TSLA"),
    ("브로드컴", "AVGO"), ("AMD", "AMD"), ("마이크론", "MU"), ("TSMC", "TSM"),
    ("ASML", "ASML"), ("팔란티어", "PLTR"), ("오라클", "ORCL"),
    ("크라우드스트라이크", "CRWD"), ("코인베이스", "COIN"),
    ("콘스텔레이션", "CEG"), ("비스트라", "VST"), ("로켓랩", "RKLB"),
]


def load_existing_calendar():
    if not OUT.exists():
        return []
    text = OUT.read_text(encoding="utf-8")
    m = re.search(r"window\.CALENDAR\s*=\s*(\[.*?\]);", text, re.S)
    if not m:
        return []
    try:
        return json.loads(m.group(1))
    except Exception:
        return []


def guess_category(title):
    t = title.upper()
    if any(k in t for k in ["FOMC", "금리", "기준금리", "ECB", "BOJ", "의사록"]):
        return "금리"
    if any(k in t for k in ["CPI", "PPI", "PCE", "물가", "인플레이션"]):
        return "물가"
    if any(k in t for k in ["고용", "실업", "NFP", "ADP", "JOLTS", "신규실업"]):
        return "고용"
    return "기타"


def fetch_econ_calendar():
    """네이버 증권 예정 경제지표 API 조회. 실패하면 None 반환."""
    try:
        req = urllib.request.Request(ECON_URL, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = json.load(r)
    except Exception as e:
        print("경제지표 API 조회 실패:", e)
        return None

    items = raw if isinstance(raw, list) else (
        raw.get("items") or raw.get("result") or raw.get("data") or raw.get("indicators") or []
    )
    if not items or not isinstance(items[0], dict):
        print("경제지표 응답 샘플:", str(raw)[:300])
        return None

    rows = []
    for it in items:
        name = it.get("indicatorName") or it.get("name") or it.get("title") or ""
        nation = it.get("nationName") or it.get("nationType") or it.get("country") or ""
        dt_raw = it.get("releaseDateTime") or it.get("releaseDate") or it.get("date") or ""
        imp = it.get("importance") or it.get("star") or 3
        prev = it.get("previousValue") or it.get("previous") or ""
        est = it.get("forecastValue") or it.get("consensus") or it.get("estimate") or ""

        if not name or not dt_raw:
            continue
        ds = str(dt_raw)
        m_date = re.search(r"(\d{4})[-./]?(\d{2})[-./]?(\d{2})", ds)
        if not m_date:
            continue
        date_str = f"{m_date.group(1)}-{m_date.group(2)}-{m_date.group(3)}"
        m_time = re.search(r"(\d{2}:\d{2})", ds)
        time_str = m_time.group(1) if m_time else "—"

        prefix = "미국 " if "US" in str(nation).upper() or "미국" in str(nation) else (
            "한국 " if "KR" in str(nation).upper() or "KOR" in str(nation).upper() or "한국" in str(nation) else ""
        )
        title = name if name.startswith(("미국", "한국")) else f"{prefix}{name}"
        note_parts = []
        if est not in ("", None):
            note_parts.append(f"예상 {est}")
        if prev not in ("", None):
            note_parts.append(f"이전 {prev}")
        try:
            imp_n = int(imp)
        except Exception:
            imp_n = 3
        rows.append([date_str, time_str, guess_category(title), title, " · ".join(note_parts), imp_n])

    if not rows:
        print("경제지표 필드 확인:", list(items[0].keys()), str(items[0])[:300])
        return None
    rows.sort(key=lambda x: (x[0], x[1]))
    return rows


def fetch_earnings(watch_list, days_ahead=60):
    """yfinance Ticker.calendar에서 향후 N일 이내 실적발표 예정일을 수집."""
    today = datetime.datetime.now(KST).date()
    limit_date = today + datetime.timedelta(days=days_ahead)
    out = []
    for name, sym in watch_list:
        try:
            cal = yf.Ticker(sym).calendar
            if not isinstance(cal, dict):
                continue
            ed = cal.get("Earnings Date")
            if not ed:
                continue
            dates = ed if isinstance(ed, (list, tuple)) else [ed]
            d0 = dates[0]
            if isinstance(d0, datetime.datetime):
                d0 = d0.date()
            elif isinstance(d0, str):
                d0 = datetime.date.fromisoformat(d0[:10])
            if not isinstance(d0, datetime.date):
                continue
            if today <= d0 <= limit_date:
                eps = cal.get("Earnings Average")
                out.append({
                    "date": d0.isoformat(),
                    "name": name,
                    "sym": sym.split(".")[0],
                    "eps": round(float(eps), 2) if eps is not None else None,
                })
        except Exception:
            continue
    out.sort(key=lambda x: (x["date"], x["name"]))
    return out


def main():
    econ = fetch_econ_calendar()
    if econ is None:
        econ = load_existing_calendar()
        print("경제지표: 기존 calendar.js 유지 (", len(econ), "건)")
    else:
        print("경제지표 갱신:", len(econ), "건")

    kr_earn = fetch_earnings(KR_EARNINGS_WATCH, days_ahead=60)
    us_earn = fetch_earnings(US_EARNINGS_WATCH, days_ahead=60)
    print(f"실적일정 수집: 국내 {len(kr_earn)}건 / 미국 {len(us_earn)}건")

    now_str = datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
    js = (
        f"// 자동 갱신: {now_str}\n"
        f"window.CALENDAR = {json.dumps(econ, ensure_ascii=False, indent=1)};\n"
        f"window.EARNINGS_KR = {json.dumps(kr_earn, ensure_ascii=False, indent=1)};\n"
        f"window.EARNINGS_US = {json.dumps(us_earn, ensure_ascii=False, indent=1)};\n"
    )
    OUT.write_text(js, encoding="utf-8")


if __name__ == "__main__":
    main()
