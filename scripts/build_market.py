"""data/market/{kr,us}/latest.json → data/market.js (대시보드가 읽는 파일)."""
import json, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load(rel):
    f = ROOT / rel
    if not f.exists():
        return {}
    return json.loads(f.read_text(encoding="utf-8"))


def value_row(x):
    return [x["name"], x["sector"], x["price"], x["pct"], f"{x['amount'] / 1e8:,.0f}억"]


def limit_row(x):
    return [x["name"], x["market"], x["price"], x["pct"], x["volume"], x.get("note", "")]


kr = load("data/market/kr/latest.json")
us = load("data/market/us/latest.json")

market = {
    "updated": f"KR {kr.get('date', '-')} 종가 · US {us.get('date', '-')} 종가",
    "kr_index": kr.get("index", []),
    "gl_index": us.get("gl_index", []),
    "rank": {
        "value": [value_row(x) for x in kr.get("value", [])],
        "limit": [limit_row(x) for x in kr.get("limit", [])],
    },
    "up10": [value_row(x) for x in kr.get("up10", [])],
}

text = "window.MARKET = " + json.dumps(market, ensure_ascii=False, indent=1) + ";\n"
(ROOT / "data/market.js").write_text(text, encoding="utf-8")
print("data/market.js 생성:", market["updated"])
