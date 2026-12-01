# 투자·경제 한눈에 보기

- `index.html` 을 브라우저로 열면 바로 보임 (데이터는 script 로 읽으므로 서버 없이 동작)
- 시장 지표: `data/market.js` / 일정: `data/calendar.js`
- 뉴스: `data/source/YYYY-MM-DD.json` 편집 → `python scripts/build_news.py` → `data/news/latest.js` 갱신
- 자동화: `scripts/fetch_news.py` (네이버 뉴스 API, 키 필요) + `.github/workflows/update-news.yml` (월~금 08:00 KST)
- GitHub Pages 배포 시 저장소 Settings > Pages 에서 main 브랜치 루트 지정
