"""Google 뉴스 RSS 수집 -> data/news/latest.js (대시보드 NEWS) + 속보(flash) + 산업 섹터(ind).
키 불필요. 실행: 평일 08:00 장전 + 09~15시 매시간 속보 갱신."""
import json, pathlib, datetime, urllib.parse, urllib.request, html, re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/news"
KST = datetime.timezone(datetime.timedelta(hours=9))
NOW = datetime.datetime.now(KST)
HEADERS = {"User-Agent": "Mozilla/5.0"}

MAX_PER_SECTION = 8
MAX_IND = 20
FLASH_HOURS = 2
FLASH_MAX = 8
BREAKING_WORDS = ["속보", "긴급", "단독"]
EXCLUDE_WORDS = ["리딩방", "무료 추천", "종목 추천", "급등주 추천"]

SECTIONS = {
    "kr": [("국내 증시", "코스피 마감"), ("반도체", "반도체 주가 삼성전자 SK하이닉스"),
           ("산업", "로봇 전력 산업 뉴스"), ("정책", "금융위 증시 정책")],
    "gl": [("미국 증시", "뉴욕증시 마감"), ("AI·반도체", "엔비디아 반도체 주가 해외")],
    "ec": [("경제지표", "경제지표 발표 물가 고용"), ("금리·환율", "한국은행 기준금리 원달러 환율"),
           ("일정", "FOMC CPI 발표 일정")],
}

# 산업 섹터: 업종별 검색어 (태그 = 업종명)
INDUSTRY = [
    ("반도체", "반도체 산업 뉴스"),
    ("2차전지·ESS", "2차전지 ESS 배터리 뉴스"),
    ("로봇·자동화", "로봇 산업 뉴스"),
    ("전력·원전", "전력 원전 송배전 뉴스"),
    ("자동차", "자동차 산업 전기차 뉴스"),
    ("조선·방산", "조선 방산 수주 뉴스"),
    ("바이오·헬스", "바이오 제약 임상 뉴스"),
    ("인터넷·소프트웨어", "AI 소프트웨어 플랫폼 뉴스"),
    ("금융·지주", "증권 은행 금융지주 뉴스"),
    ("건설·부동산", "건설 부동산 분양 뉴스"),
    ("화학·소재", "화학 소재 석유화학 뉴스"),
    ("소비재·유통", "유통 소비재 식품 뉴스"),
]


def fetch(query):
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query, "hl": "ko", "gl": "KR", "ceid": "KR:ko"})
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as r:
        root = ET.fromstring(r.read())
    items = []
    for it in root.iter("item"):
        title = html.unescape(it.findtext("title", "")).strip()
        src = it.find("source")
        press = (src.text or "").strip() if src is not None else ""
        if press and title.endswith(" - " + press):
            title = title[: -len(press) - 3]
        pub = it.findtext("pubDate")
        dt = parsedate_to_datetime(pub).astimezone(KST) if pub else None
        items.append({"t": title, "url": it.findtext("link", ""), "s": press, "dt": dt})
    return items


def is_excluded(title):
    return any(w in title for w in EXCLUDE_WORDS)


def is_flash(row):
    recent = row["dt"] and (NOW - row["dt"]) <= datetime.timedelta(hours=FLASH_HOURS)
    return bool(recent) and any(w in row["t"] for w in BREAKING_WORDS)


def to_out(x, with_tag=True):
    d = {"t": x["t"], "d": x["dt"].strftime("%m/%d %H:%M") if x["dt"] else "",
         "s": x["s"], "url": x["url"]}
    if with_tag:
        d["tag"] = x["tag"]
    return d


def main():
    seen, all_rows = set(), []
    out = {"date": NOW.date().isoformat(), "label": f"{NOW.month}/{NOW.day} 장전뉴스"}

    for sec, queries in SECTIONS.items():
        rows = []
        for tag, q in queries:
            try:
                items = fetch(q)
            except Exception as e:
                print("수집 실패:", tag, e)
                continue
            for x in items:
                key = re.sub(r"\s+", " ", x["t"])
                if not key or key in seen or is_excluded(key):
                    continue
                seen.add(key)
                x["tag"] = tag
                rows.append(x)
                all_rows.append(x)
        rows.sort(key=lambda x: x["dt"] or NOW, reverse=True)
        out[sec] = [to_out(x) for x in rows[:MAX_PER_SECTION]]

    # 산업 섹터: 업종별 최신 2건씩 모아 최대 MAX_IND
    ind_rows = []
    for tag, q in INDUSTRY:
        try:
            items = fetch(q)
        except Exception as e:
            print("산업 수집 실패:", tag, e)
            continue
        picked = 0
        for x in items:
            key = re.sub(r"\s+", " ", x["t"])
            if not key or key in seen or is_excluded(key):
                continue
            seen.add(key)
            x["tag"] = tag
            ind_rows.append(x)
            all_rows.append(x)
            picked += 1
            if picked >= 2:
                break
    ind_rows.sort(key=lambda x: x["dt"] or NOW, reverse=True)
    out["ind"] = [to_out(x) for x in ind_rows[:MAX_IND]]

    if not all_rows:
        print("수집된 기사 없음 - 기존 파일 유지")
        return

    flash_rows = sorted([x for x in all_rows if is_flash(x)], key=lambda x: x["dt"], reverse=True)
    out["flash"] = [{"t": x["t"], "d": x["dt"].strftime("%H:%M"), "s": x["s"], "url": x["url"]}
                    for x in flash_rows[:FLASH_MAX]]
    out["ticker"] = " · ".join(x["t"] for x in out["flash"]) or "속보 없음"

    text = "window.NEWS = " + json.dumps(out, ensure_ascii=False, indent=1) + ";\n"
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "latest.js").write_text(text, encoding="utf-8")
    (OUT / f"{NOW.date().isoformat()}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("저장:", NOW.date(), {k: len(out[k]) for k in ["kr", "gl", "ec", "ind", "flash"]})


if __name__ == "__main__":
    main()
