"""미국 마감 데이터 수집 (yfinance, 키 불필요).
기준일 = S&P 500 최신 거래일. 모든 종목은 이 날짜 이하의 마지막 봉을 쓴다.
결과: data/market/us/<기준일>.json, data/market/us/latest.json"""
import json, pathlib, time
import yfinance as yf

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/market/us"
REF = None  # 기준일 (S&P 500 최신 거래일)

GL_ITEMS = [
    ("S&P 500", "^GSPC", {}),
    ("나스닥 종합", "^IXIC", {}),
    ("다우", "^DJI", {}),
    ("VIX", "^VIX", {"inv": True}),
    ("미 10년 국채 금리", "^TNX", {"bp": True}),
    ("달러지수", "DX-Y.NYB", {}),
    ("WTI", "CL=F", {}),
    ("브렌트", "BZ=F", {}),
]

DETAIL_INDEX = [
    ("S&P 500", "^GSPC", {}),
    ("나스닥", "^IXIC", {}),
    ("다우", "^DJI", {}),
    ("금", "GC=F", {}),
    ("비트코인", "BTC-USD", {}),
    ("SOXX (반도체 ETF)", "SOXX", {}),
    ("WTI", "CL=F", {}),
    ("미 10년 국채 금리", "^TNX", {"bp": True}),
    ("달러인덱스", "DX-Y.NYB", {}),
]

M7 = [("애플", "AAPL"), ("마이크로소프트", "MSFT"), ("알파벳", "GOOGL"), ("아마존", "AMZN"),
      ("엔비디아", "NVDA"), ("메타", "META"), ("테슬라", "TSLA")]

SECTORS = {
    "AI·반도체": [("브로드컴", "AVGO"), ("AMD", "AMD"), ("마이크론", "MU"), ("TSMC", "TSM")],
    "반도체소부장": [("ASML", "ASML"), ("어플라이드머티리얼즈", "AMAT"), ("램리서치", "LRCX"), ("KLA", "KLAC")],
    "보안": [("크라우드스트라이크", "CRWD"), ("팔로알토", "PANW"), ("포티넷", "FTNT")],
    "로봇": [("인튜이티브서지컬", "ISRG"), ("시모보틱스", "SYM"), ("록웰오토메이션", "ROK"), ("테라다인", "TER")],
    "에너지(전력·원전·연료전지)": [("블룸에너지", "BE"), ("오클로", "OKLO"), ("콘스텔레이션", "CEG"),
                                  ("비스트라", "VST"), ("뉴스케일", "SMR")],
    "우주": [("로켓랩", "RKLB"), ("AST스페이스모바일", "ASTS"), ("인튜이티브머신즈", "LUNR"),
            ("버진갤럭틱", "SPCE"), ("플래닛랩스", "PL")],
    "코인": [("코인베이스", "COIN"), ("마이크로스트래티지", "MSTR"), ("로빈후드", "HOOD"),
            ("마라 홀딩스", "MARA"), ("라이엇 플랫폼", "RIOT"), ("이더리움", "ETH-USD"), ("솔라나", "SOL-USD")],
    "AI 소프트웨어": [("팔란티어", "PLTR"), ("오라클", "ORCL"), ("코어위브", "CRWV"), ("네비우스", "NBIS")],
}


def quote(sym):
    """기준일 이하의 마지막 두 봉을 반환: (날짜, 종가, 전일종가)."""
    try:
        h = yf.Ticker(sym).history(period="15d", interval="1d")["Close"].dropna()
    except Exception as e:
        print("조회 실패:", sym, e)
        return None
    if REF is not None:
        h = h[[ix.date() <= REF for ix in h.index]]
    if len(h) < 2:
        print("데이터 부족:", sym)
        return None
    return h.index[-1].date(), float(h.iloc[-1]), float(h.iloc[-2])


def index_item(name, sym, flags):
    q = quote(sym)
    if q is None:
        return None
    d, close, prev = q
    chg = close - prev
    if flags.get("bp"):
        item = {"name": name, "val": f"{close:.2f}%", "chg": round(chg * 100, 1), "pct": None, "bp": True}
    else:
        item = {"name": name, "val": f"{close:,.2f}", "chg": round(chg, 2),
                "pct": round(chg / prev * 100, 2)}
    item.update({k: v for k, v in flags.items() if k != "bp"})
    item["sym"] = sym
    item["date"] = f"{d.month}/{d.day} 종가"
    item["stale"] = d != REF
    item["bar_date"] = d.isoformat()
    return item


def stock_item(name, sym):
    q = quote(sym)
    if q is None:
        return None
    d, close, prev = q
    return {"name": name, "sym": sym, "price": f"{close:,.2f}",
            "pct": round((close - prev) / prev * 100, 2),
            "date": f"{d.month}/{d.day}", "stale": d != REF,
            "bar_date": d.isoformat()}


def core_fresh():
    """대표 종목 8개 중 기준일 봉이 있는 개수."""
    probe = ["AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA", "AVGO"]
    ok = 0
    for s in probe:
        q = quote(s)
        if q and q[0] == REF:
            ok += 1
    return ok, len(probe)


def main():
    global REF
    sp = quote("^GSPC")
    if sp is None:
        print("S&P 500 데이터 없음 - 저장 생략")
        return
    REF = sp[0]
    print("기준일(REF):", REF.isoformat())

    # 개별 종목 봉이 늦게 반영되는 경우를 대비해 최대 30분 재시도
    for attempt in range(6):
        ok, n = core_fresh()
        print(f"대표 종목 기준일 봉 확인: {ok}/{n}")
        if ok == n:
            break
        if attempt < 5:
            print("기준일 봉 미반영 - 5분 후 재시도")
            time.sleep(300)

    gl = [x for x in (index_item(n, s, f) for n, s, f in GL_ITEMS) if x]
    detail_index = [x for x in (index_item(n, s, f) for n, s, f in DETAIL_INDEX) if x]

    m7 = [x for x in (stock_item(n, s) for n, s in M7) if x]
    m7.sort(key=lambda x: x["pct"], reverse=True)

    sectors = {}
    for sec, items in SECTORS.items():
        rows = [x for x in (stock_item(n, s) for n, s in items) if x]
        rows.sort(key=lambda x: x["pct"], reverse=True)
        sectors[sec] = rows

    date_str = REF.isoformat()
    data = {"date": date_str, "gl_index": gl,
            "detail": {"index": detail_index, "m7": m7, "sectors": sectors}}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{date_str}.json").write_text(text, encoding="utf-8")
    (OUT / "latest.json").write_text(text, encoding="utf-8")

    all_rows = gl + detail_index + m7 + [r for v in sectors.values() for r in v]
    bad = [x for x in all_rows if x.get("stale")]
    for x in bad:
        print("  불일치:", x["name"], x.get("sym", ""), "봉 날짜:", x.get("bar_date"))
    print("저장:", date_str, "/ 기준일 불일치 종목:", len(bad), "/ 전체:", len(all_rows))


if __name__ == "__main__":
    main()
