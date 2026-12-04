"""data/market/{kr,us}/latest.json + data/themes.json -> data/market.js.
미분류 급등주는 Google 뉴스 RSS 기사를 자동 리서치해 테마를 배정한다.
국내 수급은 저장된 일별 파일을 모아 5일·20일 누적을 계산한다."""
import concurrent.futures
import json
import pathlib
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
THEME_ORDER = [
    "로봇", "반도체·전자부품", "반도체소부장", "양자보안", "전력·인프라",
    "원전", "결제·스테이블코인", "우주항공", "연료전지·수소", "태양광",
    "남북경협", "증권·지주", "관리종목·상폐기준 완화", "AI·소프트웨어",
    "2차전지/ESS", "동전주 (1,000원 미만)", "재료 미확인",
]
COIN_NAME = "동전주 (1,000원 미만)"
UNMATCHED = "재료 미확인"
MAX_PER_THEME = 5
HEADERS = {"User-Agent": "Mozilla/5.0"}
PREF_RE = re.compile(r"(?:\d*우[BC]?)$")
INVESTORS = ("personal", "foreign", "institution")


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
        if theme.startswith("_") or not isinstance(names, list):
            continue
        for n in names:
            name_to_theme.setdefault(n, theme)
    return (
        name_to_theme,
        theme_map.get("_keywords", {}),
        theme_map.get("_news_keywords", {}),
    )


def classify_static(stock, name_to_theme, keywords):
    """1차 정적 분류: 동전주 -> 사전 종목명 -> 우선주 본주 매칭 -> 종목명 키워드."""
    if stock["price"] < 1000:
        return COIN_NAME
    n = stock["name"]
    if n in name_to_theme:
        return name_to_theme[n]
    base = PREF_RE.sub("", n)
    if base != n and len(base) >= 2 and base in name_to_theme:
        return name_to_theme[base]
    for theme, kws in keywords.items():
        if any(k in n for k in kws):
            return theme
    return None


def fetch_rss_items(query, limit=5):
    q = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            root = ET.fromstring(r.read())
    except Exception:
        return []
    out = []
    for item in root.findall("./channel/item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        clean = re.sub(r"\s*-\s*[^-]+$", "", title).strip()
        if clean:
            out.append((clean, link))
    return out


def research_stock_theme(name, news_keywords):
    """2차 기사 리서치: 최근 특징주/급등 기사 제목으로 테마를 추정한다."""
    items = fetch_rss_items(f'"{name}" (특징주 OR 급등 OR 상한가 OR 강세) when:7d', limit=5)
    if not items:
        items = fetch_rss_items(f'"{name}" 주가 when:30d', limit=5)
    if not items:
        return UNMATCHED, "", ""

    scores = {}
    hit_article = {}
    for title, link in items:
        upper_t = title.upper()
        for theme, kws in news_keywords.items():
            matched = [k for k in kws if k.upper() in upper_t]
            if matched:
                scores[theme] = scores.get(theme, 0) + len(matched)
                hit_article.setdefault(theme, (title, link))

    if not scores:
        return UNMATCHED, "", ""
    best_theme = max(scores.items(), key=lambda kv: kv[1])[0]
    art_title, art_url = hit_article[best_theme]
    return best_theme, art_title, art_url


def flow_accumulate():
    """저장된 국내 일별 파일에서 수급(개인·외국인·기관, 코스피+코스닥 합)을 모아 5일·20일 누적을 계산한다."""
    by_date = {}
    for p in sorted((ROOT / "data/market/kr").glob("20*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        f = d.get("flow", {})
        vals = {inv: 0 for inv in INVESTORS}
        has = False
        for mk in ("KOSPI", "KOSDAQ"):
            for inv in INVESTORS:
                v = (f.get(mk) or {}).get(inv)
                if v is not None:
                    vals[inv] += v
                    has = True
        if has and d.get("date"):
            by_date[d["date"]] = vals

    dates = sorted(by_date)
    out = {"available_days": len(dates)}
    for n in (5, 20):
        part = dates[-n:]
        out[f"d{n}"] = {
            "days": len(part),
            "from": part[0] if part else None,
            "to": part[-1] if part else None,
            "sum": {inv: sum(by_date[d][inv] for d in part) for inv in INVESTORS},
        }
    return out


def main():
    kr = load("data/market/kr/latest.json")
    us = load("data/market/us/latest.json")
    theme_map = load("data/themes.json")
    name_to_theme, keywords, news_keywords = build_lookup(theme_map)

    groups = {t: [] for t in THEME_ORDER}
    unresolved = []

    for x in kr.get("up10", []):
        t = classify_static(x, name_to_theme, keywords)
        if t:
            groups.setdefault(t, []).append(dict(x))
        else:
            unresolved.append(dict(x))

    researched_ok = 0
    if unresolved and news_keywords:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = {
                ex.submit(research_stock_theme, x["name"], news_keywords): x
                for x in unresolved
            }
            for fut in concurrent.futures.as_completed(futs):
                x = futs[fut]
                try:
                    t, nt, nu = fut.result()
                except Exception:
                    t, nt, nu = UNMATCHED, "", ""
                if t != UNMATCHED:
                    researched_ok += 1
                    x["nt"] = nt
                    x["url"] = nu
                groups.setdefault(t, []).append(x)
    else:
        for x in unresolved:
            groups.setdefault(UNMATCHED, []).append(x)

    themes = []
    for t in THEME_ORDER:
        all_items = sorted(groups.get(t, []), key=lambda x: x["pct"], reverse=True)
        top_items = all_items[:MAX_PER_THEME]
        rows = []
        for x in top_items:
            row = {"n": x["name"], "pct": x["pct"], "u": x["upper"], "c": x["price"]}
            if x.get("url"):
                row["url"] = x["url"]
                row["nt"] = x.get("nt", "")
            rows.append(row)
        themes.append({"n": t, "tot": len(all_items), "s": rows})

    flow = kr.get("flow", {})
    flow["acc"] = flow_accumulate()

    market = {
        "updated": f"KR {kr.get('date', '-')} 종가 · US {us.get('date', '-')} 종가",
        "kr_index": kr.get("index", []),
        "gl_index": us.get("gl_index", []),
        "flow": flow,
        "rank": {
            "value": [value_row(x) for x in kr.get("value", [])],
            "limit": [limit_row(x) for x in kr.get("limit", [])],
        },
        "themes": themes,
        "us_detail": us.get("detail", {}),
    }

    text = "window.MARKET = " + json.dumps(market, ensure_ascii=False, indent=1) + ";\n"
    (ROOT / "data/market.js").write_text(text, encoding="utf-8")
    acc = flow["acc"]
    print(
        f"data/market.js 생성: {market['updated']} | "
        f"기사 리서치 분류: {researched_ok}/{len(unresolved)} | "
        f"수급 누적 가용 {acc['available_days']}일 | "
        f"표시 종목 수: {sum(len(t['s']) for t in themes)}"
    )


if __name__ == "__main__":
    main()


