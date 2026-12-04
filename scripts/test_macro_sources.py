"""거시 데이터 출처 접속 테스트 (수집·저장 없음).
재무부 FiscalData(TGA), 연준 H.4.1(WALCL·RRP), 재무부 실질금리를 각각 시도하고 결과만 출력한다.
실패해도 종료 코드 0으로 끝난다."""
import json, re, urllib.request

HEADERS = {"User-Agent": "Mozilla/5.0"}
TIMEOUT = 30


def get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.status, r.read().decode("utf-8", "ignore")


def test(name, fn):
    print(f"\n===== {name} =====")
    try:
        fn()
    except Exception as e:
        print(f"FAIL: {type(e).__name__}: {e}")


def test_tga():
    url = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/"
           "accounting/dts/operating_cash_balance?sort=-record_date&page[size]=50")
    status, body = get(url)
    rows = json.loads(body).get("data", [])
    print(f"HTTP {status}, 행 수 {len(rows)}")
    kinds = sorted({r.get("account_type", "") for r in rows})
    print("account_type 종류:", kinds)
    tga = [r for r in rows if "Treasury General Account" in r.get("account_type", "")]
    if tga:
        r = tga[0]
        print(f"OK  TGA 최신: {r['record_date']} / close_today_bal={r.get('close_today_bal')} (백만달러)")
    else:
        print("WARN: TGA 행을 찾지 못함 - 위 account_type 목록 확인")


def test_h41():
    url = "https://www.federalreserve.gov/releases/h41/current/h41.htm"
    status, html = get(url)
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    print(f"HTTP {status}, 길이 {len(text)}")
    for key in ["Total factors supplying reserve funds", "Reverse repurchase agreements",
                "Reserve Bank credit"]:
        i = text.find(key)
        if i >= 0:
            print(f"OK  '{key}' 발견: ...{text[i:i + 160]}...")
        else:
            print(f"WARN '{key}' 없음")


def test_real_yield():
    url = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
           "TextView?type=daily_treasury_real_yield_curve&field_tdr_date_value_month=202612")
    status, html = get(url)
    print(f"HTTP {status}, 길이 {len(html)}")
    print("OK  페이지 응답 수신" if status == 200 else "WARN 비정상 응답")


if __name__ == "__main__":
    test("재무부 FiscalData (TGA)", test_tga)
    test("연준 H.4.1 (WALCL·RRP)", test_h41)
    test("재무부 실질금리", test_real_yield)
    print("\n테스트 종료 (수집 데이터는 저장하지 않음)")
