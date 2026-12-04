"""상한가 눌림 후보 기록 + 다음 거래일(D+1) 성과 평가.

- 기록: data/market/kr/latest.json에서 상한가 눌림 조건을 통과한 종목을 picks.json에 저장
- 평가: 기록 다음 거래일의 시가·고가·저가·종가를 기록 종가 대비 %로 계산 (yfinance 일봉)
- 결과: data/perf/picks.json (누적), data/perf/picks.js (화면용 window.PERF)
조건값(BIG_*)은 build_market.py와 같아야 한다."""
import datetime
import json
import math
import pathlib

import yfinance as yf

ROOT = pathlib.Path(__file__).resolve().parent.parent
KR_LATEST = ROOT / "data/market/kr/latest.json"
THEMES = ROOT / "data/themes.json"
PERF_DIR = ROOT / "data/perf"
PICKS_JSON = PERF_DIR / "picks.json"
PICKS_JS = PERF_DIR / "picks.js"

BIG_UPPER_ONLY = True
BIG_MIN_AMOUNT_EOK = 500
BIG_MIN_VOLUME = 1_000_000
BIG_N = 10
LOSS_LINE = -5.0  # 장중 저가가 이 값 이하로 밀리면 '크게 밀림'으로 집계


def load_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def theme_map():
    """themes.json의 stocks 목록으로 종목명 -> 테마명 매핑 (사전 분류만 사용)."""
    cfg = load_json(THEMES, {})
    m = {}
    for t in cfg.get("themes", []):
        for s in t.get("stocks", []):
            m.setdefault(s, t["name"])
    return m


def suffix_of(market):
    text = str(market)
    return ".KQ" if ("KOSDAQ" in text.upper() or "코스닥" in text) else ".KS"


def pick_candidates(kr, tmap):
    """상한가 + 거래대금 + 거래량 조건을 통과한 종목을 거래대금 큰 순으로 최대 BIG_N개."""
    passed = []
    for x in kr.get("up10", []):
        if BIG_UPPER_ONLY and not x.get("upper"):
            continue
        if x.get("amount", 0) < BIG_MIN_AMOUNT_EOK * 1e8:
            continue
        if x.get("volume", 0) < BIG_MIN_VOLUME:
            continue
        passed.append(x)
    passed.sort(key=lambda x: x["amount"], reverse=True)

    rows = []
    for x in passed[:BIG_N]:
        rows.append({
            "date": kr["date"],
            "code": x["code"],
            "name": x["name"],
            "sym": x["code"] + suffix_of(x.get("market", "")),
            "close": x["price"],
            "pct": x["pct"],
            "amt_eok": round(x["amount"] / 1e8),
            "vol_man": round(x["volume"] / 1e4),
            "theme": tmap.get(x["name"], "재료 미확인"),
            "status": "pending",
            "d1": None,
        })
    return rows


def fetch_bars(sym, start, end):
    hist = yf.Ticker(sym).history(start=start, end=end, auto_adjust=False)
    if hist is None or hist.empty:
        return {}
    bars = {}
    for idx, row in hist.iterrows():
        bars[idx.strftime("%Y-%m-%d")] = row
    return bars


def evaluate(p, latest_date):
    """D+1 결과를 채운다. 아직 다음 거래일이 없으면 pending 유지. 성공하면 True."""
    if p.get("status") == "done":
        return False

    base_d = datetime.date.fromisoformat(p["date"])
    end_d = datetime.date.fromisoformat(latest_date) + datetime.timedelta(days=3)
    start = (base_d - datetime.timedelta(days=3)).isoformat()
    end = end_d.isoformat()

    bars = fetch_bars(p["sym"], start, end)
    if not bars and p["sym"].endswith(".KS"):
        p["sym"] = p["sym"][:-3] + ".KQ"
        bars = fetch_bars(p["sym"], start, end)
    if not bars or p["date"] not in bars:
        return False

    later = sorted(d for d in bars if d > p["date"])
    if not later:
        return False
    d1 = later[0]
    if d1 > latest_date:  # 아직 확정되지 않은 날짜는 평가하지 않음
        return False

    row = bars[d1]
    vals = [row["Open"], row["High"], row["Low"], row["Close"]]
    if any(v is None or (isinstance(v, float) and math.isnan(v)) for v in vals):
        return False

    base = float(p["close"])

    def ret(v):
        return round((float(v) / base - 1) * 100, 2)

    p["d1"] = {
        "date": d1,
        "open": ret(row["Open"]),
        "high": ret(row["High"]),
        "low": ret(row["Low"]),
        "close": ret(row["Close"]),
    }
    p["status"] = "done"
    return True


def summarize(picks):
    done = [p for p in picks if p.get("status") == "done" and p.get("d1")]
    pending = sum(1 for p in picks if p.get("status") != "done")
    out = {"n": len(done), "pending": pending}
    if not done:
        return out

    cl = [p["d1"]["close"] for p in done]
    op = [p["d1"]["open"] for p in done]
    hi = [p["d1"]["high"] for p in done]
    lo = [p["d1"]["low"] for p in done]

    def avg(xs):
        return round(sum(xs) / len(xs), 2)

    best = max(done, key=lambda p: p["d1"]["close"])
    worst = min(done, key=lambda p: p["d1"]["close"])
    out.update({
        "win_rate": round(sum(1 for v in cl if v > 0) / len(done) * 100, 1),
        "avg_open": avg(op),
        "avg_high": avg(hi),
        "avg_low": avg(lo),
        "avg_close": avg(cl),
        "loss_share": round(sum(1 for v in lo if v <= LOSS_LINE) / len(done) * 100, 1),
        "best": {"name": best["name"], "date": best["date"], "close": best["d1"]["close"]},
        "worst": {"name": worst["name"], "date": worst["date"], "close": worst["d1"]["close"]},
    })
    return out


def main():
    kr = load_json(KR_LATEST, {})
    if not kr.get("date"):
        print("국내 데이터 없음 - 성과 기록 생략")
        return

    PERF_DIR.mkdir(parents=True, exist_ok=True)
    store = load_json(PICKS_JSON, {"picks": []})
    picks = store.get("picks", [])
    keys = {(p["date"], p["code"]) for p in picks}

    added = 0
    for p in pick_candidates(kr, theme_map()):
        k = (p["date"], p["code"])
        if k not in keys:
            picks.append(p)
            keys.add(k)
            added += 1

    evaluated = 0
    for p in picks:
        try:
            if evaluate(p, kr["date"]):
                evaluated += 1
        except Exception as e:
            print(f"평가 실패: {p.get('name')} {p.get('date')} - {e}")

    picks.sort(key=lambda p: (p["date"], p.get("amt_eok", 0)), reverse=True)
    summary = summarize(picks)
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))

    PICKS_JSON.write_text(json.dumps({"picks": picks}, ensure_ascii=False, indent=1), encoding="utf-8")
    payload = {
        "updated": now.strftime("%Y-%m-%d %H:%M KST"),
        "summary": summary,
        "picks": picks,
    }
    PICKS_JS.write_text("window.PERF = " + json.dumps(payload, ensure_ascii=False, indent=1) + ";\n", encoding="utf-8")

    print(f"성과 추적: 신규 기록 {added}건 / 이번에 평가 완료 {evaluated}건 / "
          f"전체 평가 {summary['n']}건 / 대기 {summary['pending']}건")


if __name__ == "__main__":
    main()
