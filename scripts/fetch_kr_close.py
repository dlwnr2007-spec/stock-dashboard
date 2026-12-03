"""국내 마감 데이터 수집 (네이버 증권 내부 데이터, 키 불필요).
저장 날짜는 실행일이 아니라 네이버가 준 거래일 기준이다.
결과: data/market/kr/<거래일>.json, data/market/kr/latest.json"""
import json, pathlib, datetime, re, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/market/kr"
KST = datetime.timezone(datetime.timedelta(hours=9))
BASE = "https://m.stock.naver.com/api"
DEPOSIT_URL = "https://stock.naver.com/market/stock/kr/deposit"
HEADERS = {"User-Agent": "Mozilla/5.0"}
UP10_PCT = 10.0
VALUE_N = 30
LIMIT_N = 15
CLOSE_CUTOFF = (15, 35)  # 이 시각 이전에 당일 데이터면 장중 값으로 보고 저장 생략
MARKETS = [("KOSPI", "코스피"), ("KOSDAQ", "코스닥")]


def get_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def num(s):
    return float(str(s).replace(",", ""))


def index_latest(code):
    return get_json(f"{BASE}/index/{code}/price?pageSize=2&page=1")[0]


def index_row(name, latest, trade_date):
    return {
        "name": name,
        "val": latest["closePrice"],
        "chg": round(num(latest["compareToPreviousClosePrice"]), 2),
        "pct": round(num(latest["fluctuationsRatio"]), 2),
        "date": f"{trade_date.month}/{trade_date.day} 종가",
    }


def flow_of(code):
    t = get_json(f"{BASE}/index/{code}/integration").get("dealTrendInfo") or {}

    def n(k):
        v = t.get(k)
        return int(num(v)) if v not in (None, "") else None

    return {"bizdate": t.get("bizdate"), "personal": n("personalValue"),
            "foreign": n("foreignValue"), "institution": n("institutionalValue")}


def deposit_credit():
    req = urllib.request.Request(DEPOSIT_URL, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as r:
        text = r.read().decode("utf-8", "ignore")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"(증가|감소)\s*[\d,]+\s*억", " ", text)
    am = re.search(r"(\d{1,3}(?:,\d{3})+)\s*억", text)
    if not am:
        raise RuntimeError("예탁금 금액을 찾지 못함")
    dates = list(re.finditer(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.", text[:am.start()]))
    if not dates:
        raise RuntimeError("날짜를 찾지 못함")
    d = dates[-1]
    amounts = re.findall(r"(\d{1,3}(?:,\d{3})+)\s*억", text[am.start():])
    if len(amounts) < 2:
        raise RuntimeError("신용잔고 금액을 찾지 못함")
    return {
        "date": f"{d.group(1)}-{int(d.group(2)):02d}-{int(d.group(3)):02d}",
        "deposit": int(amounts[0].replace(",", "")),
        "credit": int(amounts[1].replace(",", "")),
    }


def stock_list(kind, market, size):
    return get_json(f"{BASE}/stocks/{kind}/{market}?page=1&pageSize={size}").get("stocks", [])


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
    now = datetime.datetime.now(KST)
    kospi = index_latest("KOSPI")
    kosdaq = index_latest("KOSDAQ")
    trade_date = datetime.date.fromisoformat(kospi["localTradedAt"][:10])

    if trade_date == now.date() and (now.hour, now.minute) < CLOSE_CUTOFF:
        print(f"{trade_date}: 장중 값으로 판단 - 저장 생략")
        return

    idx = [index_row("코스피", kospi, trade_date), index_row("코스닥", kosdaq, trade_date)]

    flow = {"unit": "억원"}
    for code in ["KOSPI", "KOSDAQ"]:
        try:
            flow[code] = flow_of(code)
        except Exception as e:
            print("수급 조회 실패:", code, e)
    try:
        flow["deposit"] = deposit_credit()
    except Exception as e:
        print("예탁금·신용잔고 조회 실패:", e)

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
    upper_all = sorted([x for x in up10 if x["upper"]], key=by_pct_then_amount, reverse=True)
    filler = sorted([x for x in up10 if not x["upper"]], key=by_pct_then_amount, reverse=True)
    for x in filler:
        x["note"] = "상한가 미달 · 10%↑ 보충"
    limit = (upper_all + filler)[:LIMIT_N]

    data = {"date": trade_date.isoformat(), "index": idx, "flow": flow,
            "value": value, "limit": limit, "up10": up10}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{trade_date.isoformat()}.json").write_text(text, encoding="utf-8")
    (OUT / "latest.json").write_text(text, encoding="utf-8")
    print(f"저장 {trade_date}: 거래대금 {len(value)}, 상한가 {len(limit)} (상한가 {len(upper_all)}), 10%↑ {len(up10)}")


if __name__ == "__main__":
    main()

