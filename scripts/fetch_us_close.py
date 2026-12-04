"""미국 마감 데이터 수집 (Yahoo Finance / yfinance, 키 불필요).
결과: data/market/us/<기준일>.json, data/market/us/latest.json
기준일 = M7 종목들의 최빈 거래일."""
import json, pathlib
from collections import Counter
import yfinance as yf

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/market/us"

# (표시명, 야후 티커, 옵션) — VIX 포함
INDEX = [
    ("S&P 500", "^GSPC", {}),
    ("나스닥 종합", "^IXIC", {}),
    ("다우", "^DJI", {}),
    ("미 10년 국채 금리", "^TNX", {"bp": True}),
    ("달러인덱스", "DX-Y.NYB", {}),
    ("WTI", "CL=F", {}),
    ("금", "GC=F", {}),
    ("SOXX (반도체 ETF)", "SOXX", {}),
    ("비트코인", "BTC-USD", {}),
    ("VIX", "^VIX", {}),
]
GL_NAMES = {"S&P 500", "나스닥 종합", "다우", "미 10년 국채 금리", "달러인덱스", "WTI"}

M7 = [
    ("애플", "AAPL"), ("마이크로소프트", "MSFT"), ("알파벳", "GOOGL"), ("아마존", "AMZN"),
    ("엔비디아", "NVDA"), ("메타", "META"), ("테슬라", "TSLA"),
]

SECTORS = {
    "AI·반도체": [("브로드컴", "AVGO"), ("AMD", "AMD"), ("마이크론", "MU"), ("TSMC", "TSM")],
    "반도체소부장": [("ASML", "ASML"), ("어플라이드머티리얼즈", "AMAT"), ("램리서치", "LRCX"), ("KLA", "KLAC")],
    "보안": [("크라우드스트라이크", "CRWD"), ("팔로알토", "PANW"), ("포티넷", "FTNT")],
    "로봇": [("인튜이티브서지컬", "ISRG"), ("시모보틱스", "SYM"), ("록웰오토메이션", "ROK"), ("테라다인", "TER")],
    "에너지(전력·원전·연료전지)": [
        ("블룸에너지", "BE"), ("오클로", "OKLO"), ("콘스텔레이션", "CEG"),
        ("비스트라", "VST"), ("뉴스케일", "SMR"),
    ],
    "우주": [
        ("로켓랩", "RKLB"), ("AST스페이스모바일", "ASTS"), ("인튜이티브머신즈", "LUNR"),
        ("버진갤럭틱", "SPCE"), ("플래닛랩스", "PL"), ("스페이스X", "SPCX"),
    ],
    "코인": [
        ("코인베이스", "COIN"), ("마이크로스트래티지", "MSTR"), ("로빈후드", "HOOD"),
        ("마라 홀딩스", "MARA"), ("라이엇 플랫폼", "RIOT"),
        ("이더리움", "ETH-USD"), ("솔라나", "SOL-USD"),
    ],
    "AI 소프트웨어": [("팔란티어", "PLTR"), ("오라클", "ORCL"), ("코어위브", "CRWV"), ("네비우스", "NBIS")],
}


def fetch_quote(sym):
    """최근 5거래일 일봉에서 최신 종가·전일 대비·등락률·거래일을 계산한다."""
    try:
        hist = yf.Ticker(sym).history(period="5d", auto_adjust=False)
        if hist is None or hist.empty:
            return None
        hist = hist.dropna(subset=["Close"])
        if len(hist) < 2:
            return None
        cur = float(hist["Close"].iloc[-1])
        prev = float(hist["Close"].iloc[-2])
        if prev == 0:
            return None
        chg = cur - prev
        pct = (chg / prev) * 100.0
        bar_date = hist.index[-1].strftime("%Y-%m-%d")
        return {"close": cur, "chg": chg, "pct": pct, "date": bar_date}
    except Exception as e:
        print("조회 오류:", sym, e)
        return None


def md(d):
    return f"{int(d[5:7])}/{int(d[8:10])}"


def index_item(name, sym, r, ref, flags):
    if flags.get("bp"):
        it = {
            "name": name,
            "val": f"{r['close']:.2f}%",
            "chg": round(r["chg"] * 100, 1),
            "pct": None,
            "bp": True,
        }
    else:
        it = {
            "name": name,
            "val": f"{r['close']:,.2f}",
            "chg": round(r["chg"], 2),
            "pct": round(r["pct"], 2),
        }
    it.update({
        "sym": sym,
        "date": md(r["date"]) + " 종가",
        "stale": r["date"] != ref,
        "bar_date": r["date"],
    })
    return it


def stock_row(name, sym, r, ref):
    return {
        "name": name,
        "sym": sym,
        "price": f"{r['close']:,.2f}",
        "pct": round(r["pct"], 2),
        "date": md(r["date"]),
        "stale": r["date"] != ref,
        "bar_date": r["date"],
    }


def main():
    m7_res = [(n, s, fetch_quote(s)) for n, s in M7]
    dates = [r["date"] for _, _, r in m7_res if r and r["date"]]
    if not dates:
        print("M7 데이터 없음 - 저장 생략")
        return
    ref = Counter(dates).most_common(1)[0][0]
    print("기준일:", ref)

    detail_index, gl = [], []
    for name, sym, flags in INDEX:
        r = fetch_quote(sym)
        if r is None:
            print("조회 실패:", name, sym)
            continue
        it = index_item(name, sym, r, ref, flags)
        detail_index.append(it)
        if name in GL_NAMES:
            gl.append(it)

    m7 = [stock_row(n, s, r, ref) for n, s, r in m7_res if r]
    m7.sort(key=lambda x: x["pct"], reverse=True)

    sectors = {}
    for sec, items in SECTORS.items():
        rows = []
        for n, s in items:
            r = fetch_quote(s)
            if r:
                rows.append(stock_row(n, s, r, ref))
            else:
                print("조회 실패:", s)
        rows.sort(key=lambda x: x["pct"], reverse=True)
        sectors[sec] = rows

    data = {
        "date": ref,
        "gl_index": gl,
        "detail": {"index": detail_index, "m7": m7, "sectors": sectors},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1)
    (OUT / f"{ref}.json").write_text(text, encoding="utf-8")
    (OUT / "latest.json").write_text(text, encoding="utf-8")

    all_rows = gl + detail_index + m7 + [r for v in sectors.values() for r in v]
    bad = [x for x in all_rows if x.get("stale")]
    for x in bad:
        print("  기준일 다름:", x["name"], x.get("sym", ""), x.get("bar_date"))
    print("저장:", ref, "/ 기준일 다름:", len(bad), "/ 전체:", len(all_rows))


if __name__ == "__main__":
    main()

