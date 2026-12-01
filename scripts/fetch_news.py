"""네이버 뉴스 검색 API로 당일 뉴스를 모아 data/source/<오늘>.json 생성.
키가 없으면 아무것도 하지 않고 종료(기존 데이터 유지). 환경변수: NAVER_CLIENT_ID, NAVER_CLIENT_SECRET"""
import os, re, json, html, urllib.parse, urllib.request, datetime, pathlib
from email.utils import parsedate_to_datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
CID, CSEC = os.environ.get("NAVER_CLIENT_ID"), os.environ.get("NAVER_CLIENT_SECRET")
KST = datetime.timezone(datetime.timedelta(hours=9))
TODAY = datetime.datetime.now(KST).date().isoformat()
API = "https://" + "openapi" + ".naver" + ".com/v1/search/news.json"

QUERIES = {  # 섹션: [(태그, 검색어)]
    "kr": [("국내 증시", "코스피 마감 외국인 수급"), ("반도체", "반도체 주가 SK하이닉스 삼성전자"),
           ("로봇", "로봇 관련주 테마"), ("정책", "증시 정책 금융위")],
    "gl": [("미국 증시", "뉴욕증시 마감 나스닥"), ("AI·반도체", "엔비디아 AI 반도체 주가")],
    "ec": [("경제지표", "경제지표 발표 물가 고용"), ("금리·환율", "기준금리 환율 원달러"), ("일정", "이번주 경제 일정 FOMC CPI")],
}

def search(q):
    url = API + "?" + urllib.parse.urlencode({"query": q, "display": 10, "sort": "date"})
    req = urllib.request.Request(url, headers={"X-Naver-Client-Id": CID, "X-Naver-Client-Secret": CSEC})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)["items"]

def clean(t): return html.unescape(re.sub(r"<[^>]+>", "", t)).strip()

def main():
    if not (CID and CSEC):
        print("NAVER 키 없음 - 수집 생략"); return
    out = {"date": TODAY, "label": f"{int(TODAY[5:7])}/{int(TODAY[8:])} 장전뉴스"}
    seen = set()
    for sec, qs in QUERIES.items():
        rows = []
        for tag, q in qs:
            for it in search(q):
                title = clean(it["title"])
                if title in seen: continue
                seen.add(title)
                dt = parsedate_to_datetime(it["pubDate"]).astimezone(KST)
                link = it.get("originallink") or it["link"]
                rows.append((dt, {"tag": tag, "t": title, "d": dt.strftime("%m/%d"),
                                  "s": urllib.parse.urlparse(link).netloc, "url": link}))
        rows.sort(key=lambda x: x[0], reverse=True)
        out[sec] = [r[1] for r in rows[:6]]
    out["ticker"] = " · ".join(r["t"] for r in out.get("kr", [])[:3]) or "뉴스 수집 중"
    (ROOT / "data/source").mkdir(parents=True, exist_ok=True)
    (ROOT / "data/source" / f"{TODAY}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", TODAY, {k: len(out[k]) for k in ["kr", "gl", "ec"]})

if __name__ == "__main__":
    main()
