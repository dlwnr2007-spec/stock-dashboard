"""data/market/{kr,us}/latest.json + data/themes.json -> data/market.js (대시보드가 읽는 파일)."""
import json, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
THEME_ORDER = [
    "로봇", "반도체·전자부품", "반도체소부장", "양자보안", "전력·인프라",
    "우주항공", "연료전지·수소", "태양광", "원전", "남북경협", "증권·지주",
    "관리종목·상폐기준 완화", "AI·소프트웨어", "2차전지/ESS",
    "동전주 (1,000원 미만)", "재료 미확인",
]
COIN_NAME = "동전주 (1,000원 미만)"
UNMATCHED = "재료 미확인"


def load(rel):
    f = ROOT / rel
    if not f.exists():
        return {}
    return json.loads(f.read_text(encoding="utf-8"))


def value_row(x):
    return [x["name"], x["sector"], x["price"], x["pct"], f"{x['amount'] / 1e8:,.0f}억"]


def limit_row(x):
    return [x["name"], x["market"], x["price"], x["pct"], x["volume"], x.get("note", "")]


def classify(stock, name_to_theme):
    if stock["price"] < 1000:
        return COIN_NAME
    return name_to_theme.get(stock["name"], UNMATCHED)


kr = load("data/market/kr/latest.json")
us = load("data/market/us/latest.json")
theme_map = load("data/themes.json")

name_to_theme = {}
for theme, names in theme_map.items():
    for n in names:
        name_to_theme.setdefault(n, theme)

groups = {t: [] for t in THEME_ORDER}
for x in kr.get("up10", []):
    groups[classify(x, name_to_theme)].append(x)

themes = []
for t in THEME_ORDER:
    items = sorted(groups[t], key=lambda x: x["pct"], reverse=True)
    themes.append({
        "n": t,
        "s": [{"n": x["name"], "pct": x["pct"], "u": x["upper"], "c": x["price"]} for x in items],
    })

market = {
    "updated": f"KR {kr.get('date', '-')} 종가 · US {us.get('date', '-')} 종가",
    "kr_index": kr.get("index", []),
    "gl_index": us.get("gl_index", []),
    "rank": {
        "value": [value_row(x) for x in kr.get("value", [])],
        "limit": [limit_row(x) for x in kr.get("limit", [])],
    },
    "themes": themes,
}

text = "window.MARKET = " + json.dumps(market, ensure_ascii=False, indent=1) + ";\n"
(ROOT / "data/market.js").write_text(text, encoding="utf-8")
print("data/market.js 생성:", market["updated"], "테마 종목 수:", sum(len(t["s"]) for t in themes))
