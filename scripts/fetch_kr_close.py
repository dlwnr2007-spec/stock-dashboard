"""국내 마감 데이터 수집 (네이버 증권 내부 데이터, 키 불필요).
저장 날짜는 실행일이 아니라 네이버가 준 거래일 기준이다.
결과: data/market/kr/<거래일>.json, data/market/kr/latest.json"""
import json, pathlib, datetime, re, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/market/kr"
KST = datetime.timezone(datetime.timedelta(hours=9))
BASE = "https://m.stock.naver.com/api"
DEPOSIT_API = "https://stock.naver.com/api/domestic/market/trendDeposit?startIdx=0&pageSize=10"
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


def _pick(obj, keys):
    for k in keys:
        if k in obj and obj[k] not in (None, ""):
            return obj[k]
    return None


def _to_int(v):
    if v is None:
        return None
    s = re.sub(r"[^0-9\-]", "", str(v))
    return int(s) if s not in ("", "-") else None


def deposit_credit():
    """네이버 증권 증시자금동향 JSON API에서 예탁금·신용잔고 최신값과 최근 10일 추이를 수집."""
    req = urllib.request.Request(
        DEPOSIT_API,
        headers={**HEADERS, "Referer": "https://stock.naver.com/market/stock/kr/deposit"},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        raw = json.load(r)

    items = raw if isinstance(raw, list) else (
        raw.get("items") or raw.get("result") or raw.get("data") or raw.get("list") or []
    )
    if not items or not isinstance(items[0], dict):
        print("예탁금 API 응답 샘플:", str(raw)[:300])
        raise RuntimeError("예탁금 목록 파싱 실패")

    history = []
    for it in items[:10]:
        dt = _pick(it, ["baseDate", "bizdate", "tradedAt", "date", "stdDt", "basDt"])
        dep = _to_int(_pick(it, ["customerDeposit", "deposit", "depositAmount", "custDeposit", "investorDeposit"]))
        dep_chg = _to_int(_pick(it, ["customerDepositChange", "depositChange", "depositDiff", "custDepositChange"]))
        cred = _to_int(_pick(it, ["creditBalance", "credit", "creditAmount", "marginLoan", "creditLoan"]))
        cred_chg = _to_int(_pick(it, ["creditBalanceChange", "creditChange", "creditDiff", "creditLoanChange"]))
        if dt and dep is not None and cred is not None:
            ds = re.sub(r"[^0-9]", "", str(dt))
            if len(ds) >= 8:
                dt = f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}"
            history.append({
                "date": dt,
                "deposit": dep,
                "deposit_chg": dep_chg,
                "credit": cred,
                "credit_chg": cred_chg,
            })

    if not history:
        print("예탁금 항목 키 확인:", list(items[0].keys()), str(items[0])[:300])
        raise RuntimeError("예탁금 필드 매칭 실패")

    latest = history[0]
    return {
        "date": latest["date"],
        "deposit": latest["deposit"],
        "deposit_chg": latest["deposit_chg"],
        "credit": latest["credit"],
        "credit_chg": latest["credit_chg"],
        "history": history,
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


