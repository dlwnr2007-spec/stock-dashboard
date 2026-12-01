"""국내 지수 마감 수집 (네이버 증권 내부 데이터, 키 불필요, 표준 라이브러리만 사용).
실행: 평일 16:30 KST (.github/workflows/kr-close.yml)
결과: data/market/kr/<YYYY-MM-DD>.json, data/market/kr/latest.json
순위(value, limit, up10)는 아직 비워 둔다."""
import json, pathlib, datetime, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/market/kr"
KST = datetime.timezone(datetime.timedelta(hours=9))
TODAY = datetime.datetime.now(KST).date()
HEADERS = {"User-Agent": "Mozilla/5.0"}

INDEXES = [("코스피", "KOSPI"), ("코스닥", "KOSDAQ")]


def get_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def index_row(name, code):
    rows = get_json(f"https://m.stock.naver.com/api/index/{code}/price?pageSize=2&page=1")
    latest = rows[0]
    traded = datetime.date.fromisoformat(latest["localTradedAt"])
    if traded != TODAY:
        return None  # 오늘 종가가 아직 없음(휴장일 등)
    chg = float(latest["compareToPreviousClosePrice"].replace(",", ""))
    pct = float(latest["fluctuationsRatio"].replace(",", ""))
    return {
        "name": name,
        "val": latest["closePrice"],
        "chg": round(chg, 2),
        "pct": round(pct, 2),
        "date": f"{TODAY.month}/{TODAY.day} 종가",
    }


def main():
    idx = []
    for name, code in INDEXES:
        row = index_row(name, code)
        if row is None:
            print(f"{name}: 오늘 종가 없음(휴장 가능) - 저장 생략")
            return
        idx.append(row)

    data = {"date": TODAY.isoformat(), "index": idx, "value": [], "limit": [], "up10": []}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{TODAY.isoformat()}.json").write_text(text, encoding="utf-8")
    (OUT / "latest.json").write_text(text, encoding="utf-8")
    print("저장:", TODAY, [(x["name"], x["val"], x["pct"]) for x in idx])


if __name__ == "__main__":
    main()
