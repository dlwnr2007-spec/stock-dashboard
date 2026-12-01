"""국내 장 마감 데이터 수집 (pykrx, 키 불필요).
실행: 평일 16:30 KST (.github/workflows/kr-close.yml)
결과: data/market/kr/<YYYY-MM-DD>.json, data/market/kr/latest.json
휴장일이거나 오늘 데이터가 아직 없으면 저장하지 않고 종료한다."""
import json, pathlib, datetime
from pykrx import stock

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/market/kr"
KST = datetime.timezone(datetime.timedelta(hours=9))
TODAY = datetime.datetime.now(KST).date()
YMD = TODAY.strftime("%Y%m%d")

INDEXES = [("코스피", "1001"), ("코스닥", "2001"), ("코스피200", "1028")]
ETN_WORDS = ("ETN", "인버스", "레버리지")
UP10_PCT = 10.0
LIMIT_UP_PCT = 29.5


def index_rows():
    rows = []
    start = (TODAY - datetime.timedelta(days=14)).strftime("%Y%m%d")
    for name, code in INDEXES:
        df = stock.get_index_ohlcv(start, YMD, code)
        if len(df) < 2:
            raise RuntimeError(f"{name} 지수 데이터 부족")
        if df.index[-1].date() != TODAY:
            return None  # 오늘 데이터 없음 (휴장 가능)
        close = float(df.iloc[-1]["종가"])
        prev = float(df.iloc[-2]["종가"])
        chg = close - prev
        rows.append({
            "name": name,
            "val": f"{close:,.2f}",
            "chg": round(chg, 2),
            "pct": round(chg / prev * 100, 2),
            "date": f"{TODAY.month}/{TODAY.day} 종가",
        })
    return rows


def main():
    idx = index_rows()
    if idx is None:
        print("오늘 지수 데이터 없음(휴장 가능) - 저장 생략")
        return

    df = stock.get_market_ohlcv_by_ticker(YMD, market="ALL")
    df = df[df["종가"] > 0]
    if df.empty:
        print("주가 데이터 없음 - 저장 생략")
        return

    kospi = set(stock.get_market_ticker_list(YMD, market="KOSPI"))
    etfs = set(stock.get_etf_ticker_list(YMD))
    df = df[~df.index.isin(list(etfs))]

    sector = {}
    for mkt in ("KOSPI", "KOSDAQ"):
        try:
            sc = stock.get_market_sector_classifications(YMD, market=mkt)
            sector.update(sc["업종명"].to_dict())
        except Exception as e:
            print("업종 조회 실패:", mkt, e)

    # 이름 조회가 느리므로 거래대금 상위 80 + 10% 이상 상승 종목만 조회
    cand = set(df.sort_values("거래대금", ascending=False).head(80).index)
    cand |= set(df[df["등락률"] >= UP10_PCT].index)

    rows = []
    for tk in cand:
        r = df.loc[tk]
        name = stock.get_market_ticker_name(tk)
        if any(w in name for w in ETN_WORDS):
            continue
        rows.append({
            "code": tk,
            "name": name,
            "market": "코스피" if tk in kospi else "코스닥",
            "sector": sector.get(tk, "-"),
            "price": int(r["종가"]),
            "pct": round(float(r["등락률"]), 2),
            "amount": int(r["거래대금"]),
            "volume": int(r["거래량"]),
        })

    value = sorted(rows, key=lambda x: x["amount"], reverse=True)[:15]
    up10 = sorted([x for x in rows if x["pct"] >= UP10_PCT], key=lambda x: x["pct"], reverse=True)
    limit = [x for x in up10 if x["pct"] >= LIMIT_UP_PCT]

    data = {"date": TODAY.isoformat(), "index": idx, "value": value, "limit": limit, "up10": up10}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{TODAY.isoformat()}.json").write_text(text, encoding="utf-8")
    (OUT / "latest.json").write_text(text, encoding="utf-8")
    print(f"저장 {TODAY}: 거래대금 {len(value)}, 상한가 {len(limit)}, 10%↑ {len(up10)}")


if __name__ == "__main__":
    main()
