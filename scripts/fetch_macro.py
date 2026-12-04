"""거시 유동성 수집 (FRED CSV, 키 불필요).
순유동성 = 연준 대차대조표(WALCL) - TGA(WTREGEN) - 역레포(RRPONTSYD), 단위 10억달러.
실패해도 빠르게 종료하고, 기존 macro.js를 그대로 둔다.
결과: data/macro.js (window.MACRO)"""
import bisect, csv, datetime, io, json, pathlib, time, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/macro.js"
KST = datetime.timezone(datetime.timedelta(hours=9))
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}"
HEADERS = {"User-Agent": "Mozilla/5.0"}
TRIES = 2
TIMEOUT = 15


def fred(series_id):
    """FRED 시계열을 [(날짜, 값)] 오름차순으로 반환. 실패하면 예외를 올린다."""
    last_err = None
    for attempt in range(1, TRIES + 1):
        try:
            req = urllib.request.Request(FRED_URL.format(series_id), headers=HEADERS)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                text = r.read().decode("utf-8", "ignore")
            break
        except Exception as e:
            last_err = e
            print(f"[{series_id}] 시도 {attempt}/{TRIES} 실패: {e}")
            time.sleep(2)
    else:
        raise last_err

    rows = []
    reader = csv.reader(io.StringIO(text))
    next(reader, None)  # 헤더
    for row in reader:
        if len(row) < 2 or row[1] in ("", "."):
            continue
        try:
            rows.append((row[0], float(row[1])))
        except ValueError:
            continue
    return rows


def build():
    walcl = fred("WALCL")       # 주간, 백만달러
    tga = fred("WTREGEN")       # 주간, 10억달러
    rrp = fred("RRPONTSYD")     # 일간, 10억달러
    real10 = fred("DFII10")     # 일간, %

    tga_d = [d for d, _ in tga]
    rrp_d = [d for d, _ in rrp]

    series = []
    for d, w in walcl[-60:]:
        i = bisect.bisect_right(tga_d, d) - 1
        j = bisect.bisect_right(rrp_d, d) - 1
        if i < 0 or j < 0:
            continue
        walcl_bn = w / 1000.0
        t = tga[i][1]
        r = rrp[j][1]
        series.append({
            "date": d,
            "net": round(walcl_bn - t - r, 1),
            "walcl": round(walcl_bn, 1),
            "tga": round(t, 1),
            "rrp": round(r, 1),
        })

    if len(series) < 5:
        print("순유동성 계산 데이터 부족 - 저장 생략")
        return

    latest = series[-1]
    chg4w = round(latest["net"] - series[-5]["net"], 1)
    real_last = real10[-1] if real10 else None
    real_prev = real10[-21] if len(real10) > 21 else None

    macro = {
        "updated": datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "net": series[-12:],
        "net_latest": latest["net"],
        "net_chg4w": chg4w,
        "net_trend": "증가" if chg4w > 0 else "감소" if chg4w < 0 else "보합",
        "real10": {
            "date": real_last[0] if real_last else None,
            "val": round(real_last[1], 2) if real_last else None,
            "chg1m": round(real_last[1] - real_prev[1], 2) if real_last and real_prev else None,
        },
    }
    OUT.write_text("window.MACRO = " + json.dumps(macro, ensure_ascii=False, indent=1) + ";\n", encoding="utf-8")
    print(f"macro.js 저장: 순유동성 {latest['net']}십억달러 (4주 {chg4w:+}) / 실질금리 {macro['real10']['val']}%")


def main():
    try:
        build()
    except Exception as e:
        print("거시 데이터 수집 실패 - 기존 macro.js 유지:", e)


if __name__ == "__main__":
    main()
