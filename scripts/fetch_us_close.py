"""미국 장 마감 데이터 수집 (yfinance, 키 불필요).
실행: 화~토 06:30 KST (.github/workflows/us-close.yml)
결과: data/market/us/<YYYY-MM-DD>.json, data/market/us/latest.json"""
import json, pathlib
import yfinance as yf

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/market/us"

ITEMS = [
    ("S&P 500", "^GSPC", {}),
    ("나스닥 종합", "^IXIC", {}),
    ("다우", "^DJI", {}),
    ("VIX", "^VIX", {"inv": True}),
    ("미 10년 국채 금리", "^TNX", {"bp": True}),
    ("달러지수", "DX-Y.NYB", {}),
    ("WTI", "CL=F", {}),
    ("브렌트", "BZ=F", {}),
]


def last_two(sym):
    h = yf.Ticker(sym).history(period="10d", interval="1d")["Close"].dropna()
    if len(h) < 2:
        raise RuntimeError(f"{sym} 데이터 부족")
    return h.index[-1].date(), float(h.iloc[-1]), float(h.iloc[-2])


def main():
    ref_date = None
    gl = []
    for name, sym, flags in ITEMS:
        d, close, prev = last_two(sym)
        if sym == "^GSPC":
            ref_date = d
        chg = close - prev
        if flags.get("bp"):  # 금리는 bp 단위로 표시
            item = {"name": name, "val": f"{close:.2f}%", "chg": round(chg * 100, 1), "pct": None, "bp": True}
        else:
            item = {"name": name, "val": f"{close:,.2f}", "chg": round(chg, 2),
                    "pct": round(chg / prev * 100, 2)}
        item.update({k: v for k, v in flags.items() if k != "bp"})
        item["date"] = f"{d.month}/{d.day} 종가"
        gl.append(item)

    date_str = ref_date.isoformat() if ref_date else ""
    data = {"date": date_str, "gl_index": gl}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{date_str}.json").write_text(text, encoding="utf-8")
    (OUT / "latest.json").write_text(text, encoding="utf-8")
    print("저장:", date_str, len(gl), "항목")


if __name__ == "__main__":
    main()
