"""테마 분류 + 상한가 재료 리서치 + data/market.js 빌드.
- 테마 규칙은 data/themes.json 에서만 수정한다.
- 상한가 눌림 후보 조건은 아래 BIG_ 숫자만 바꾸면 된다.
분류 우선순위: 동전주 > 종목 사전(stocks) > 우선주 본주 > 종목명 키워드(keywords)
             > 최근 기사 리서치(news) > 재료 미확인"""
import concurrent.futures
import functools
import json
import pathlib
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

# ===== 상한가 눌림 후보 조건 (여기 숫자만 바꾸면 됨) =====
BIG_UPPER_ONLY = True          # True = 상한가로 마감한 종목만
BIG_MIN_AMOUNT_EOK = 500       # 거래대금 하한 (억 원)
BIG_MIN_VOLUME = 1_000_000     # 거래량 하한 (주)
BIG_N = 10                     # 최대 표시 개수
# ===== 재료 기사 검색 기간 (일) =====
MATERIAL_DAYS = 3

ROOT = pathlib.Path(__file__).resolve().parent.parent
HEADERS = {"User-Agent": "Mozilla/5.0"}
COIN_NAME = "동전주 (1,000원 미만)"
UNMATCHED = "재료 미확인"
INVESTORS = ("personal", "foreign", "institution")
PREF_RE = re.compile(r"^(.+?)\d*우[BC]?$")
ASCII_RE = re.compile(r"^[A-Za-z0-9 .+\-]+$")
PREFIX_RE = re.compile(r"^\s*(?:[\[\(【<][^\]\)】>]{1,12}[\]\)】>]\s*)+")


def load(rel):
    f = ROOT / rel
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def load_config():
    cfg = load("data/themes.json")
    settings = {"max_per_theme": 5, "news_days": 7, "coin_price": 1000, "research_workers": 4}
    for k in settings:
        if k in cfg.get("_settings", {}):
            settings[k] = cfg["_settings"][k]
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


@functools.lru_cache(maxsize=512)
def fetch_rss(query, limit=8):
    """Google 뉴스 RSS 검색. [(제목, 링크)] 튜플을 돌려준다. 실패하면 빈 튜플."""
    url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(query) + "&hl=ko&gl=KR&ceid=KR:ko"
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=8) as r:
            root = ET.fromstring(r.read())
    except Exception:
        return tuple()
    out = []
    for item in root.findall("./channel/item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        clean = re.sub(r"\s*-\s*[^-]+$", "", title).strip()   # 끝의 ' - 언론사' 제거
        if clean:
            out.append((clean, link))
    return tuple(out)


def score_themes(titles, news_rules):
    """기사 제목들에서 테마 키워드 점수를 매겨 (최고 테마, 근거 제목 인덱스)를 돌려준다."""
    scores, first_hit = {}, {}
    for i, title in enumerate(titles):
        for theme, kws in news_rules:
            hits = [k for k in kws if has_kw(k, title)]
            if hits:
                scores[theme] = scores.get(theme, 0) + len(hits)
                first_hit.setdefault(theme, i)
    if not scores:
        return None, None
    best = max(scores, key=scores.get)
    return best, first_hit[best]


def research(name, news_rules, days):
    """테마 분류용: 최근 특징주·급등 기사 제목으로 테마를 추정. 근거가 없으면 None."""
    items = fetch_rss(f'"{name}" (특징주 OR 급등 OR 상한가 OR 강세) when:{days}d')
    if not items:
        items = fetch_rss(f'"{name}" 주가 when:30d')
    titles = [t for t, _ in items]
    best, idx = score_themes(titles, news_rules)
    if not best:
        return None
    return best, items[idx][0], items[idx][1]


def find_material(name, news_rules, known_theme):
    """상한가 재료 리서치: 종목명이 들어간 최근 특징주 기사 제목을 재료로 쓰고, 관련 테마를 붙인다."""
    queries = [
        f'"{name}" (특징주 OR 상한가 OR 급등) when:{MATERIAL_DAYS}d',
        f'"{name}" when:{MATERIAL_DAYS}d',
        f'"{name}" (특징주 OR 상한가 OR 급등) when:7d',
    ]
    items = ()
    for q in queries:
        items = fetch_rss(q)
        if items:
            break
    if not items:
        return {"m": "", "url": "", "theme": known_theme or ""}

    # 종목명이 제목에 들어간 기사를 우선 사용
    with_name = [(t, u) for t, u in items if name in t] or list(items)
    title, url = with_name[0]
    material = PREFIX_RE.sub("", title).strip()

    theme = known_theme
    if not theme or theme in (COIN_NAME, UNMATCHED):
        best, _ = score_themes([t for t, _ in with_name], news_rules)
        theme = best or theme or ""
    return {"m": material, "url": url, "theme": theme if theme != UNMATCHED else ""}


def value_row(x):
    return [x["name"], x["sector"], x["price"], x["pct"], f"{x['amount'] / 1e8:,.0f}억"]


def limit_row(x, mat):
    m = mat.get(x["code"], {})
    return [x["name"], x["market"], x["price"], x["pct"], x["volume"], x.get("note", ""),
            m.get("m", ""), m.get("url", ""), m.get("theme", "")]


def pick_big(up10):
    """상한가 마감 + 거래대금·거래량 조건을 모두 만족하는 종목을 거래대금 큰 순으로 최대 BIG_N개."""
    out = []
    for x in up10:
        if BIG_UPPER_ONLY and not x["upper"]:
            continue
        if x["amount"] < BIG_MIN_AMOUNT_EOK * 1e8 or x["volume"] < BIG_MIN_VOLUME:
            continue
        out.append(x)
    out.sort(key=lambda x: x["amount"], reverse=True)
    return out[:BIG_N]


def big_row(x, mat):
    m = mat.get(x["code"], {})
    return {
        "n": x["name"], "c": x["price"], "pct": x["pct"], "u": x["upper"],
        "amt": f"{x['amount'] / 1e8:,.0f}억",
        "vol": f"{x['volume'] / 1e4:,.0f}",
        "m": m.get("m", ""), "url": m.get("url", ""), "theme": m.get("theme", ""),
    }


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
    limit = kr.get("limit", [])

    # ---------- 1. 테마 분류 ----------
    groups = {t: [] for t in theme_order}
    theme_of = {}            # 종목코드 -> 테마
    pending = []
    for x in up10:
        t = classify_static(x, stock_map, name_rules, st["coin_price"])
        if t:
            groups[t].append(dict(x))
            theme_of[x["code"]] = t
        else:
            pending.append(dict(x))

    researched = 0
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
                theme_of[x["code"]] = theme
                researched += 1
                print(f"[리서치] {x['name']} -> {theme} | {title}")
            else:
                groups[UNMATCHED].append(x)
                theme_of[x["code"]] = UNMATCHED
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

    # ---------- 2. 상한가 눌림 후보 ----------
    big = pick_big(up10)

    # ---------- 3. 재료 리서치 (상한가 순위 + 눌림 후보) ----------
    targets = {}
    for x in limit + big:
        targets.setdefault(x["code"], x)
    material = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=st["research_workers"]) as ex:
        futs = {
            ex.submit(find_material, x["name"], news_rules, theme_of.get(code)): code
            for code, x in targets.items()
        }
        for fut in concurrent.futures.as_completed(futs):
            code = futs[fut]
            try:
                material[code] = fut.result()
            except Exception:
                material[code] = {"m": "", "url": "", "theme": theme_of.get(code, "")}
            m = material[code]
            print(f"[재료] {targets[code]['name']} | {m['theme'] or '-'} | {m['m'] or '기사 없음'}")

    # ---------- 4. market.js 저장 ----------
    flow = kr.get("flow", {})
    flow["acc"] = flow_accumulate()

    market = {
        "updated": f"KR {kr.get('date', '-')} 종가 · US {us.get('date', '-')} 종가",
        "kr_index": kr.get("index", []),
        "gl_index": us.get("gl_index", []),
        "flow": flow,
        "rank": {
            "value": [value_row(x) for x in kr.get("value", [])],
            "limit": [limit_row(x, material) for x in limit],
        },
        "big": [big_row(x, material) for x in big],
        "big_rule": {
            "upper_only": BIG_UPPER_ONLY,
            "min_amount_eok": BIG_MIN_AMOUNT_EOK,
            "min_volume": BIG_MIN_VOLUME,
            "n": BIG_N,
        },
        "themes": themes_out,
        "us_detail": us.get("detail", {}),
    }

    text = "window.MARKET = " + json.dumps(market, ensure_ascii=False, indent=1) + ";\n"
    (ROOT / "data/market.js").write_text(text, encoding="utf-8")
    found = sum(1 for m in material.values() if m.get("m"))
    print(
        f"data/market.js 생성: {market['updated']} | 상승 종목 {len(up10)} | "
        f"리서치 분류 {researched}/{len(pending)} | "
        f"눌림 후보 {len(big)}종목 | 재료 확인 {found}/{len(material)} | "
        f"수급 누적 가용 {flow['acc']['available_days']}일"
    )


if __name__ == "__main__":
    main()


