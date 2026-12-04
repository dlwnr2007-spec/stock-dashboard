"""data/market/{kr,us}/latest.json + data/themes.json -> data/market.js."""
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
KEYWORD_KEY = "_keywords"


def load(rel):
    f = ROOT / rel
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def value_row(x):
    return [x["name"], x["sector"], x["price"], x["pct"], f"{x['amount'] / 1e8:,.0f}억"]


def limit_row(x):
    return [x["name"], x["market"], x["price"], x["pct"], x["volume"], x.get("note", "")]


def build_lookup(theme_map):
    name_to_theme = {}
    for theme, names in theme_map.items():
        if theme == KEYWORD_KEY:
            continue
        for n in names:
            name_to_theme.setdefault(n, theme)
    return name_to_theme, theme_map.get(KEYWORD_KEY, {})


def classify(stock, name_to_theme, keywords):
    if stock["price"] < 1000:
        return COIN_NAME
    n = stock["name"]
    if n in name_to_theme:
        return name_to_theme[n]
    for theme, kws in keywords.items():
        if any(k in n for k in kws):
            return theme
    return UNMATCHED


def main():
    kr = load("data/market/kr/latest.json")
    us = load("data/market/us/latest.json")
    theme_map = load("data/themes.json")
    name_to_theme, keywords = build_lookup(theme_map)

    groups = {t: [] for t in THEME_ORDER}
    for x in kr.get("up10", []):
        groups.setdefault(classify(x, name_to_theme, keywords), []).append(x)

    themes = []
    for t in THEME_ORDER:
        items = sorted(groups.get(t, []), key=lambda x: x["pct"], reverse=True)
        themes.append({
            "n": t,
            "s": [{"n": x["name"], "pct": x["pct"], "u": x["upper"], "c": x["price"]} for x in items],
        })

    market = {
        "updated": f"KR {kr.get('date', '-')} 종가 · US {us.get('date', '-')} 종가",
        "kr_index": kr.get("index", []),
        "gl_index": us.get("gl_index", []),
        "flow": kr.get("flow", {}),
        "rank": {
            "value": [value_row(x) for x in kr.get("value", [])],
            "limit": [limit_row(x) for x in kr.get("limit", [])],
        },
        "themes": themes,
        "us_detail": us.get("detail", {}),
    }

    text = "window.MARKET = " + json.dumps(market, ensure_ascii=False, indent=1) + ";\n"
    (ROOT / "data/market.js").write_text(text, encoding="utf-8")
    print("data/market.js 생성:", market["updated"],
          "테마 종목 수:", sum(len(t["s"]) for t in themes))


if __name__ == "__main__":
    main()

