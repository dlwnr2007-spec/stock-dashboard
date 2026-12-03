"""미국 마감 데이터 수집 (네이버 증권 내부 API, 키 불필요).
결과: data/market/us/<기준일>.json, data/market/us/latest.json
기준일 = M7 종목들의 최빈 거래일."""
import json, pathlib, urllib.request
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/market/us"
BASE = "https://api.stock.naver.com"
HDR = {"User-Agent": "Mozilla/5.0"}

# (표시명, API 경로, 옵션)
# TODO 항목: 금·비트코인(달러 가격)은 주소 확인 후 경로를 채우세요
INDEX = [
    ("S&P 500", "index/.INX", {}),
    ("나스닥 종합", "index/.IXIC", {}),
    ("다우", "index/.DJI", {}),
    ("미 10년 국채 금리", "marketindex/bond/US10YT=RR", {"bp": True}),
    ("달러인덱스", "marketindex/exchange/.DXY", {}),
    ("WTI", "marketindex/energy/CLcv1", {}),
    ("금", "TODO", {}),
    ("SOXX (반도체 ETF)", "stock/SOXX.O", {}),
    ("비트코인", "TODO", {}),
]
GL_NAMES = {"S&P 500", "나스닥 종합", "다우", "미 10년 국채 금리", "달러인덱스", "WTI"}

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
            ("마라 홀딩스", "MARA"), ("라이엇 플랫폼", "RIOT")],
    "AI 소프트웨어": [("팔란티어", "PLTR"), ("오라클", "ORCL"), ("코어위브", "CRWV"), ("네비우스", "NBIS")],
}


def fetch(path):
    """네이버 API 응답(JSON) 읽기. 실패하면 None."""
    if path == "TODO":
        return None
    req = urllib.request.Request(f"{BASE}/{path}", headers=HDR)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def num(s):
    return float(str(s).replace(",", ""))


def parse(d):
    """두 가지 응답 형식을 같은 모양으로 맞춘다.
    - 주식/ETF: closePriceRaw, compareToPreviousClosePriceRaw(부호 있음)
    - 지수·환율·금리·원자재: closePrice, fluctuations(부호 없음) + fluctuationsType으로 방향 판단"""
    if not d or "closePrice" not in d and "closePriceRaw" not in d:
        return None
    if "closePriceRaw" in d:
        close = float(d["closePriceRaw"])
        chg = float(d["compareToPreviousClosePriceRaw"])
        pct = float(d["fluctuationsRatioRaw"])
    else:
        sign = -1 if d.get("fluctuationsType", {}).get("name") == "FALLING" else 1
        close = num(d["closePrice"])
        chg = sign * num(d["fluctuations"])
        pct = sign * num(d["fluctuationsRatio"])
    return {"close": close, "chg": chg, "pct": pct, "date": d.get("localTradedAt", "")[:10]}


def stock(code):
    """미국 개별 종목: 나스닥(.O) 또는 뉴욕(.N) 순서로 시도."""
    for suf in (".O", ".N"):
        r = parse(fetch(f"stock/{code}{suf}/basic"))
        if r:
            return r
    return None


def md(d):
    return f"{int(d[5:7])}/{int(d[8:10])}"


def index_item(name, r, ref, flags, path):
    if flags.get("bp"):
        it = {"name": name, "val": f"{r['close']:.2f}%", "chg": round(r["chg"] * 100, 1), "pct": None, "bp": True}
    else:
        it = {"name": name, "val": f"{r['close']:,.2f}", "chg": round(r["chg"], 2), "pct": round(r["pct"], 2)}
    it.update({"sym": path.split("/")[-1], "date": md(r["date"]) + " 종가",
               "stale": r["date"] != ref, "bar_date": r["date"]})
    return it


def stock_row(name, sym, r, ref):
    return {"name": name, "sym": sym, "price": f"{r['close']:,.2f}", "pct": round(r["pct"], 2),
            "date": md(r["date"]), "stale": r["date"] != ref, "bar_date": r["date"]}


def main():
    m7_res = [(n, s, stock(s)) for n, s in M7]
    dates = [r["date"] for _, _, r in m7_res if r and r["date"]]
    if not dates:
        print("M7 데이터 없음 - 저장 생략")
        return
    ref = Counter(dates).most_common(1)[0][0]
    print("기준일:", ref)

    detail_index, gl = [], []
    for name, path, flags in INDEX:
        r = parse(fetch(path))
        if r is None:
            print("조회 실패/미설정:", name, path)
            continue
        it = index_item(name, r, ref, flags, path)
        detail_index.append(it)
        if name in GL_NAMES:
            gl.append(it)

    m7 = [stock_row(n, s, r, ref) for n, s, r in m7_res if r]
    m7.sort(key=lambda x: x["pct"], reverse=True)

    sectors = {}
    for sec, items in SECTORS.items():
        rows = []
        for n, s in items:
            r = stock(s)
            if r:
                rows.append(stock_row(n, s, r, ref))
            else:
                print("조회 실패:", s)
        rows.sort(key=lambda x: x["pct"], reverse=True)
        sectors[sec] = rows

    data = {"date": ref, "gl_index": gl,
            "detail": {"index": detail_index, "m7": m7, "sectors": sectors}}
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
