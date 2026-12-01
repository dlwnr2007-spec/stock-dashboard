"""국내 마감 데이터 수집 (네이버 증권 내부 데이터, 키 불필요).
지수 + 거래대금 상위 30 + 상한가(최대 15) + 10% 이상 상승 (ETF/ETN 제외).
결과: data/market/kr/<날짜>.json, data/market/kr/latest.json"""
import json, pathlib, datetime, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/market/kr"
KST = datetime.timezone(datetime.timedelta(hours=9))
TODAY = datetime.datetime.now(KST).date()
BASE = "https://m.stock.naver.com/api"
HEADERS = {"User-Agent": "Mozilla/5.0"}
UP10_PCT = 10.0
VALUE_N = 30
LIMIT_N = 15
MARKETS = [("KOSPI", "코스피"), ("KOSDAQ", "코스닥")]


def get_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def num(s):
    return float(str(s).replace(",", ""))


def index_row(name, code):
    rows = get_json(f"{BASE}/index/{code}/price?pageSize=2&page=1")
    latest = rows[0]
    if datetime.date.fromisoformat(latest["localTradedAt"]) != TODAY:
        return None
    return {
        "name": name,
        "val": latest["closePrice"],
        "chg": round(num(latest["compareToPreviousClosePrice"]), 2),
        "pct": round(num(latest["fluctuationsRatio"]), 2),
        "date": f"{TODAY.month}/{TODAY.day} 종가",
    }


def stock_list(kind, market, size):
    data = get_json(f"{BASE}/stocks/{kind}/{market}?page=1&pageSize={size}")
    return data.get("stocks", [])


def to_row(s, market_name):
    return {
        "code": s["itemCode"],
        "name": s["stockName"],
        "market": market_name,
        "sector": "-",
        "price": int(s["closePriceRaw"]),
        "pct": round(num(s["fluctuationsRatio"]), 2),
        "amount": int(s["accumulatedTradingValueRaw"]),
        "volume": int(s["accumulatedTradingVolumeRaw"]),
        "upper": s["compareToPreviousPrice"]["name"] == "UPPER_LIMIT",
        "note": "",
    }


def by_pct_then_amount(x):
    return (x["pct"], x["amount"])


def main():
    idx = []
    for name, code in [("코스피", "KOSPI"), ("코스닥", "KOSDAQ")]:
        row = index_row(name, code)
        if row is None:
            print(f"{name}: 오늘 종가 없음(휴장 가능) - 저장 생략")
            return
        idx.append(row)

    # 거래대금 상위 (ETF/ETN 제외)
    value_pool = {}
    for mk, mk_name in MARKETS:
        try:
            for s in stock_list("quantTop", mk, 100):
                if s.get("stockEndType") != "stock":
                    continue
                r = to_row(s, mk_name)
                value_pool[r["code"]] = r
        except Exception as e:
            print("거래대금 조회 실패:", mk, e)
    value = sorted(value_pool.values(), key=lambda x: x["amount"], reverse=True)[:VALUE_N]

    # 상승률 상위 (ETF/ETN 제외) -> 상한가, 10% 이상
    move_pool = {}
    for mk, mk_name in MARKETS:
        try:
            for s in stock_list("up", mk, 100):
                if s.get("stockEndType") != "stock":
                    continue
                r = to_row(s, mk_name)
                move_pool[r["code"]] = r
        except Exception as e:
            print("상승률 조회 실패:", mk, e)

    up10 = sorted(
        [x for x in move_pool.values() if x["pct"] >= UP10_PCT or x["upper"]],
        key=by_pct_then_amount, reverse=True,
    )

    # 상한가 목록: 상한가 전부 + 부족하면 10% 이상 상승 종목으로 보충 (최대 15)
    upper_all = sorted([x for x in up10 if x["upper"]], key=by_pct_then_amount, reverse=True)
    filler = sorted([x for x in up10 if not x["upper"]], key=by_pct_then_amount, reverse=True)
    for x in filler:
        x["note"] = "상한가 미달 · 10%↑ 보충"
    limit = (upper_all + filler)[:LIMIT_N]

    data = {"date": TODAY.isoformat(), "index": idx,
            "value": value, "limit": limit, "up10": up10}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{TODAY.isoformat()}.json").write_text(text, encoding="utf-8")
    (OUT / "latest.json").write_text(text, encoding="utf-8")
    print(f"저장 {TODAY}: 거래대금 {len(value)}, 상한가 {len(limit)} (상한가 {len(upper_all)}), 10%↑ {len(up10)}")


if __name__ == "__main__":
    main()
