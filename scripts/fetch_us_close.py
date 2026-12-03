def main():
    global REF
    from collections import Counter

    # 기준일 = M7 종목들이 가진 가장 많이 나온 최신 봉 날짜
    # (S&P 500 봉이 개별 종목보다 먼저 들어와 생기는 불일치를 막기 위함)
    latest = []
    for _, s in M7:
        h = history_close(s)
        if h is not None and len(h):
            latest.append(h.index[-1].date())
    if not latest:
        print("M7 데이터 없음 - 저장 생략")
        return
    REF = Counter(latest).most_common(1)[0][0]
    print("M7 마지막 봉:", sorted(set(d.isoformat() for d in latest)))
    print("기준일(REF):", REF.isoformat())

    gl = [x for x in (index_item(n, s, f) for n, s, f in GL_ITEMS) if x]
    detail_index = [x for x in (index_item(n, s, f) for n, s, f in DETAIL_INDEX) if x]

    m7 = [x for x in (stock_item(n, s) for n, s in M7) if x]
    m7.sort(key=lambda x: x["pct"], reverse=True)

    sectors = {}
    for sec, items in SECTORS.items():
        rows = [x for x in (stock_item(n, s) for n, s in items) if x]
        rows.sort(key=lambda x: x["pct"], reverse=True)
        sectors[sec] = rows

    date_str = REF.isoformat()
    data = {"date": date_str, "gl_index": gl,
            "detail": {"index": detail_index, "m7": m7, "sectors": sectors}}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{date_str}.json").write_text(text, encoding="utf-8")
    (OUT / "latest.json").write_text(text, encoding="utf-8")

    all_rows = gl + detail_index + m7 + [r for v in sectors.values() for r in v]
    bad = [x for x in all_rows if x.get("stale")]
    for x in bad:
        print("  불일치:", x["name"], x.get("sym", ""), "봉 날짜:", x.get("bar_date"))
    print("저장:", date_str, "/ 기준일 불일치 종목:", len(bad), "/ 전체:", len(all_rows))

