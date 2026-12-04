name: 국내 장 마감 수집

on:
  schedule:
    - cron: "10 8 * * 1-5"  # 평일 KST 17:10
  workflow_dispatch:

permissions:
  contents: write

concurrency:
  group: market-data
  cancel-in-progress: false

jobs:
  kr:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - name: 패키지 설치
        run: pip install --quiet yfinance
      - name: 국내 마감 수집
        run: python scripts/fetch_kr_close.py
      - name: 빌드 (재료·성과 추적 포함)
        run: |
          git pull --rebase --autostash
          python scripts/build_market.py
      - name: 변경 커밋
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add data/market/kr data/market.js data/perf
          git diff --cached --quiet || git commit -m "KR close $(date -u +%Y-%m-%d)"
          git push

