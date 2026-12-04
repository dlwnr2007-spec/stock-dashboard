"""테마 분류 + data/market.js 빌드.
모든 분류 규칙은 data/themes.json에서만 수정한다.
분류 우선순위: 동전주 > 종목 사전(stocks) > 우선주 본주 > 종목명 키워드(keywords)
             > 최근 기사 리서치(news) > 재료 미확인
거래대금 1,000억↑ + 상승률 20%↑ 종목은 상승률 10%↑ 전체 목록에서 뽑아 market.big으로 내보낸다."""
import concurrent.futures
import json
import pathlib
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
HEADERS = {"User-Agent": "Mozilla/5.0"}
COIN_NAME = "동전주 (1,000원 미만)"
UNMATCHED = "재료 미확인"
INVESTORS = ("personal", "foreign", "institution")
PREF_RE = re.compile(r"^(.+?)\d*우[BC]?$")
ASCII_RE = re.compile(r"^[A-Za-z0-9 .+\-]+$")
BIG_MIN_AMOUNT = 1000 * 1e8   # 거래대금 1,000억 원 이상
BIG_MIN_PCT = 20.0            # 상승률 20% 이상
BIG_N = 10                    # 최대 표시 개수


def load(rel):
    f = ROOT / rel
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def load_config():
    cfg = load("data/themes.json")
    settings = {"max_per_theme": 5, "news_days": 7, "coin_price": 1000, "research_workers": 4}
    settings.update(cfg.get("_settings", {}))
    return settings, cfg.get("themes", [])


def has_kw(kw, text):
    """영문·숫자 키워드는 단어 경계로 비교해 'AI'가 'CHAIN' 등에 걸리지 않게 한다."""
    if ASCII_RE.match(kw):
        return re.search(rf"(?<![A-Za-z0-9]){re.escape(kw)}(?![A-Za-z0-9])", text, re.I) is not None
    return kw in text


def base_name(name):
    """대원전선우 -> 대원전선 (우선주면 본주 이름, 아니면 None)"""
    m = PREF_RE.match(name)
    if m and len(m.group(1)) >= 2:
        return m.group(1)
    return None


def build_stock_map(themes):
    m = {}
    for t in themes:
        for s in t.get("stocks", []):
            m.setdefault(s, t["name"])
    return m


def classify_static(stock, stock_map, name_rules, coin_price):
    if stock["price"] < coin_price:
        return COIN_NAME
    n = stock["name"]
    if n in stock_map:
        return stock_map[n]
    b = base_name(n)
    if b and b in stock_map:
        return stock_map[b]
    for theme, kws in name_rules:
        if any(has_kw(k, n) for k in kws):
            return theme
    return None


def fetch_rss(query, limit=6):
    url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(query) + "&hl=ko&gl=KR&ceid=KR:ko"
    try:
        req = urllib.request.Request(url, headers=HEADERS)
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


def research(name, news_rules, days):
    """최근 특징주·급등 기사 제목으로 테마 점수를 매긴다. 근거가 없으면 None."""
    items = fetch_rss(f'"{name}" (특징주 OR 급등 OR 상한가 OR 강세) when:{days}d')
    if not items:
        items = fetch_rss(f'"{name}" 주가 when:30d')
    scores, art = {}, {}
    for title, link in items:
        for theme, kws in news_rules:
            hits = [k for k in kws if has_kw(k, title)]
            if hits:
                scores[theme] = scores.get(theme, 0) + len(hits)
                art.setdefault(theme, (title, link))
    if not scores:
        return None
    best = max(scores, key=scores.get)
    return best, art[best][0], art[best][1]


def value_row(x):
    return [x["name"], x["sector"], x["price"], x["pct"], f"{x['amount'] / 1e8:,.0f}억"]


def limit_row(x):
    return [x["name"], x["market"], x["price"], x["pct"], x["volume"], x.get("note", "")]


def big_row(x):
    return {
        "n": x["name"],
        "c": x["price"],
        "pct": x["pct"],
        "amt": f"{x['amount'] / 1e8:,.0f}억",
        "u": x["upper"],
    }


def big_movers(up10):
    """거래대금 1,000억↑ + 상승률 20%↑ 종목을 거래대금 큰 순으로 최대 10개."""
    picked = [
        x for x in up10
        if x["pct"] >= BIG_MIN_PCT and x["amount"] >= BIG_MIN_AMOUNT
    ]
    picked.sort(key=lambda x: x["amount"], reverse=True)
    return [big_row(x) for x in picked[:BIG_N]]


def flow_accumulate():
    """저장된 국내 일별 파일에서 수급(코스피+코스닥 합)의 5일·20일 누적을 계산한다."""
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
    st, themes = load_config()
    stock_map = build_stock_map(themes)
    name_rules = [(t["name"], t.get("keywords", [])) for t in themes]
    news_rules = [(t["name"], t.get("news", [])) for t in themes]
    theme_order = [t["name"] for t in themes] + [COIN_NAME, UNMATCHED]

    kr = load("data/market/kr/latest.json")
    us = load("data/market/us/latest.json")

    groups = {t: [] for t in theme_order}
    pending = []
    for x in kr.get("up10", []):
        t = classify_static(x, stock_map, name_rules, st["coin_price"])
        if t:
            groups[t].append(dict(x))
        else:
            pending.append(dict(x))

    researched = 0
    if pending:
        with concurrent.futures.ThreadPoolExecutor(max_workers=st["research_workers"]) as ex:
            futs = {ex.submit(research, x["name"], news_rules, st["news_days"]): x for x in pending}
            for fut in concurrent.futures.as_completed(futs):
                x = futs[fut]
                try:
                    res = fut.result()
                except Exception:
                    res = None
                if res:
                    theme, title, url = res
                    x["nt"], x["url"] = title, url
                    groups[theme].append(x)
                    researched += 1
                    print(f"[리서치] {x['name']} -> {theme} | {title}")
                else:
                    groups[UNMATCHED].append(x)
                    print(f"[미분류] {x['name']} (근거 기사 없음)")

    themes_out = []
    for t in theme_order:
        items = sorted(groups.get(t, []), key=lambda x: x["pct"], reverse=True)
        rows = []
        for x in items[: st["max_per_theme"]]:
            row = {"n": x["name"], "pct": x["pct"], "u": x["upper"], "c": x["price"]}
            if x.get("url"):
                row["url"] = x["url"]
                row["nt"] = x.get("nt", "")
            rows.append(row)
        themes_out.append({"n": t, "tot": len(items), "s": rows})

    flow = kr.get("flow", {})
    flow["acc"] = flow_accumulate()

    up10 = kr.get("up10", [])
    big = big_movers(up10)

    market = {
        "updated": f"KR {kr.get('date', '-')} 종가 · US {us.get('date', '-')} 종가",
        "kr_index": kr.get("index", []),
        "gl_index": us.get("gl_index", []),
        "flow": flow,
        "rank": {
            "value": [value_row(x) for x in kr.get("value", [])],
            "limit": [limit_row(x) for x in kr.get("limit", [])],
        },
        "big": big,
        "themes": themes_out,
        "us_detail": us.get("detail", {}),
    }

    text = "window.MARKET = " + json.dumps(market, ensure_ascii=False, indent=1) + ";\n"
    (ROOT / "data/market.js").write_text(text, encoding="utf-8")
    print(
        f"data/market.js 생성: {market['updated']} | "
        f"상승 종목 {len(up10)} | 사전·키워드 분류 {len(up10) - len(pending)} | "
        f"리서치 분류 {researched}/{len(pending)} | "
        f"1,000억↑·20%↑ {len(big)}종목 | "
        f"수급 누적 가용 {flow['acc']['available_days']}일"
    )


if __name__ == "__main__":
    main()



