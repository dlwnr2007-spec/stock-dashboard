"""테마 분류 + 종목 순위(거래대금 상위 30·상한가 도달·상한가 눌림 후보) + 재료 기사 연결 + data/market.js 빌드.
- 테마 규칙과 설정은 data/themes.json에서만 수정한다.
- 재료 기사는 Google 뉴스 RSS에서 가져오며, 종목명이 제목에 들어간 기사만 채택한다(연관성 확인).
- 이력(연속·재상한가)은 저장된 일별 파일(data/market/kr/*.json)로 계산한다."""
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

BIG_MIN_AMOUNT_EOK = 500      # 상한가 눌림 후보: 거래대금 500억 이상
BIG_MIN_VOLUME = 1_000_000    # 상한가 눌림 후보: 거래량 100만주 이상
BIG_N = 10
NEWS_WORKERS = 6


def load(rel):
    f = ROOT / rel
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def load_config():
    cfg = load("data/themes.json")
    st = {"max_per_theme": 5, "coin_price": 1000, "news_days": 7}
    st.update(cfg.get("_settings", {}))
    return st, cfg.get("themes", [])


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


def fetch_news_items(name, days):
    """종목별 최근 특징주·급등 기사 목록. 없으면 30일 주가 기사로 한 번 더 찾는다."""
    items = fetch_rss(f'"{name}" (특징주 OR 급등 OR 상한가 OR 강세) when:{days}d')
    if not items:
        items = fetch_rss(f'"{name}" 주가 when:30d')
    return items


def pick_material(name, items):
    """연관성 확인: 종목명이 제목에 들어간 첫 기사를 재료로 채택한다."""
    for title, link in items:
        if name in title:
            return {"t": title, "url": link}
    return None


def theme_from_items(items, news_rules):
    """미분류 종목의 기사 제목 키워드로 테마를 추정한다."""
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


def upper_history():
    """저장된 일별 파일을 날짜순으로 읽어 날짜별 상한가 종목 코드 집합 목록을 만든다."""
    sets = []
    for p in sorted((ROOT / "data/market/kr").glob("20*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        sets.append({x["code"] for x in d.get("up10", []) if x.get("upper")})
    return sets


def hist_label(code, sets):
    if not sets or code not in sets[-1]:
        return ""
    flags = [code in s for s in sets]
    streak = 0
    for f in reversed(flags):
        if f:
            streak += 1
        else:
            break
    cnt20 = sum(flags[-20:])
    if streak >= 2:
        return f"{streak}일 연속 상한가"
    if cnt20 >= 2:
        return f"최근 20일 {cnt20}회 상한가"
    return "20일 내 첫 상한가" if len(sets) > 1 else "이력 1일차"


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
    up10 = kr.get("up10", [])
    value_list = kr.get("value", [])
    limit_list = kr.get("limit", [])

    big_src = [
        x for x in up10
        if x.get("upper") and x["amount"] >= BIG_MIN_AMOUNT_EOK * 1e8 and x["volume"] >= BIG_MIN_VOLUME
    ]
    big_src.sort(key=lambda x: x["amount"], reverse=True)
    big_src = big_src[:BIG_N]

    # 1차 분류(사전·키워드)
    groups = {t: [] for t in theme_order}
    pending = []
    for x in up10:
        t = classify_static(x, stock_map, name_rules, st["coin_price"])
        if t:
            groups[t].append(dict(x))
        else:
            pending.append(dict(x))

    # 뉴스 조회 (종목별 한 번만, 병렬)
    names = {x["name"] for x in pending + value_list + limit_list + big_src}
    news = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=NEWS_WORKERS) as ex:
        futs = {ex.submit(fetch_news_items, n, st["news_days"]): n for n in names}
        for fut in concurrent.futures.as_completed(futs):
            try:
                news[futs[fut]] = fut.result()
            except Exception:
                news[futs[fut]] = []

    # 2차 분류(미분류 종목은 기사 제목으로 테마 추정)
    researched = 0
    for x in pending:
        res = theme_from_items(news.get(x["name"], []), news_rules)
        if res:
            theme, title, url = res
            x["nt"], x["url"] = title, url
            groups[theme].append(x)
            researched += 1
        else:
            groups[UNMATCHED].append(x)

    theme_of = {}
    for t, items in groups.items():
        for x in items:
            theme_of[x["code"]] = t

    sets = upper_history()

    def mat(name):
        return pick_material(name, news.get(name, [])) or {}

    def value_row(x):
        m = mat(x["name"])
        return {
            "n": x["name"], "sector": x.get("sector", "-"), "c": x["price"], "pct": x["pct"],
            "vol": round(x["volume"] / 1e4), "amt": round(x["amount"] / 1e8),
            "m": m.get("t", ""), "url": m.get("url", ""),
        }

    def limit_row(x):
        m = mat(x["name"])
        return {
            "n": x["name"], "market": x.get("market", ""), "c": x["price"], "pct": x["pct"],
            "vol": round(x["volume"] / 1e4), "amt": round(x["amount"] / 1e8),
            "note": x.get("note", ""), "hist": hist_label(x["code"], sets),
            "m": m.get("t", ""), "url": m.get("url", ""),
        }

    def big_row(x):
        r = limit_row(x)
        r["theme"] = theme_of.get(x["code"], "")
        r["u"] = x["upper"]
        return r

    themes_out = []
    for t in theme_order:
        items = sorted(groups.get(t, []), key=lambda x: x["pct"], reverse=True)
        up_n = sum(1 for x in items if x.get("upper"))
        rows = []
        for x in items[: st["max_per_theme"]]:
            row = {"n": x["name"], "pct": x["pct"], "u": x["upper"], "c": x["price"]}
            if x.get("url"):
                row["url"] = x["url"]
                row["nt"] = x.get("nt", "")
            rows.append(row)
        themes_out.append({"n": t, "tot": len(items), "up": up_n, "s": rows})

    flow = kr.get("flow", {})
    flow["acc"] = flow_accumulate()

    market = {
        "updated": f"KR {kr.get('date', '-')} 종가 · US {us.get('date', '-')} 종가",
        "kr_index": kr.get("index", []),
        "gl_index": us.get("gl_index", []),
        "flow": flow,
        "hist_days": len(sets),
        "rank": {
            "value": [value_row(x) for x in value_list],
            "limit": [limit_row(x) for x in limit_list],
        },
        "big": [big_row(x) for x in big_src],
        "themes": themes_out,
        "us_detail": us.get("detail", {}),
    }

    text = "window.MARKET = " + json.dumps(market, ensure_ascii=False, indent=1) + ";\n"
    (ROOT / "data/market.js").write_text(text, encoding="utf-8")
    with_news = sum(1 for r in market["rank"]["value"] + market["rank"]["limit"] if r["m"])
    print(
        f"data/market.js 생성: {market['updated']} | "
        f"리서치 분류 {researched}/{len(pending)} | "
        f"순위 재료 기사 {with_news}건 | "
        f"상한가 눌림 {len(market['big'])}종목 | "
        f"이력 {len(sets)}일 | "
        f"수급 누적 가용 {flow['acc']['available_days']}일"
    )


if __name__ == "__main__":
    main()

