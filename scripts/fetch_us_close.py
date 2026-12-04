name: 미국 장 마감 수집

on:
  schedule:
    - cron: "0 23 * * 1-5"  # 화~토 08:00 KST (미국 월~금 장 마감 후)
  workflow_dispatch:

permissions:
  contents: write

concurrency:
  group: market-data
  cancel-in-progress: false

jobs:
  us:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - name: 패키지 설치
        run: pip install --quiet yfinance
      - name: 미국 마감·경제일정·거시 수집 및 market.js 빌드
        run: |
          python scripts/fetch_us_close.py
          python scripts/fetch_calendar.py
          python scripts/fetch_macro.py
          git pull --rebase --autostash
          python scripts/build_market.py
      - name: 변경 커밋
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add data/market/us data/market.js data/calendar.js data/macro.js
          git diff --cached --quiet || git commit -m "US close, calendar & macro $(date -u +%Y-%m-%d)"
          git push


