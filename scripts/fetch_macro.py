"""거시 유동성 수집 (키 불필요, GitHub 러너에서 접속 확인된 공식 출처).
- 연준 자산(Reserve Bank credit)·역레포: 연준 H.4.1 최신 주 (수요일 기준)
- TGA(재무부 일반계정): 재무부 FiscalData 일별 데이터
- 미 10년 실질금리: 재무부 실질수익률곡선
순유동성 = 연준 자산 - TGA - 역레포 (단위 십억달러)
H.4.1은 최신 한 주만 제공하므로 실행할 때마다 data/macro_history.json에 쌓아 추세를 만든다.
어떤 단계가 실패해도 종료 코드는 0이고, 기존 data/macro.js는 그대로 둔다."""
import datetime
import html as htmllib
import json
import pathlib
import re
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data/macro.js"
HIST = ROOT / "data/macro_history.json"
KST = datetime.timezone(datetime.timedelta(hours=9))
HEADERS = {"User-Agent": "Mozilla/5.0"}
TIMEOUT = 30
TGA_URL = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/"
           "accounting/dts/operating_cash_balance?sort=-record_date&page[size]=400")
H41_URL = "https://www.federalreserve.gov/releases/h41/current/h41.htm"
REAL_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
            "TextView?type=daily_treasury_real_yield_curve&field_tdr_date_value_month={}")


def get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode("utf-8", "ignore")


def to_float(v):
    if v is None:
        return None
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def clean_html(s):
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmllib.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


# ---------- 1. TGA (재무부 FiscalData) ----------
def fetch_tga():
    """일자별 TGA 종가잔액(십억달러). {'2026-12-02': 123.4, ...}"""
    rows = json.loads(get(TGA_URL)).get("data", [])
    out = {}
    for r in rows:
        at = r.get("account_type", "")
        if "Treasury General Account" not in at or "Closing Balance" not in at:
            continue
        val = None
        # 금액 필드가 close_today_bal 또는 open_today_bal에 들어올 수 있어 순서대로 확인
        for key in ("close_today_bal", "open_today_bal"):
            val = to_float(r.get(key))
            if val is not None:
                break
        if val is not None:
            out.setdefault(r["record_date"], val / 1000.0)  # 백만달러 -> 십억달러
    if not out:
        if rows:
            print("TGA 행의 필드 목록:", list(rows[0].keys()))
        raise RuntimeError("TGA 종가 값을 찾지 못함")
    return out


# ---------- 2. 연준 H.4.1 ----------
def h41_date(txt):
    m = re.search(r"Wednesday\s+([A-Z][a-z]{2}\s+\d{1,2},\s+\d{4})", txt)
    if not m:
        return None
    s = re.sub(r"\s+", " ", m.group(1))
    return datetime.datetime.strptime(s, "%b %d, %Y").date().isoformat()


def h41_value(txt, label):
    """라벨 바로 뒤 숫자 묶음에서 마지막 값(수요일 기준)을 가져와 십억달러로 변환한다."""
    for m in re.finditer(re.escape(label), txt):
        seg = txt[m.end(): m.end() + 250]
        cut = re.search(r"[A-Za-z]", seg)   # 다음 행 라벨에서 자르기
        if cut:
            seg = seg[: cut.start()]
        nums = re.findall(r"\d{1,3}(?:,\d{3})+", seg)
        if len(nums) >= 3:
            return float(nums[-1].replace(",", "")) / 1000.0   # 백만달러 -> 십억달러
    raise RuntimeError(f"H.4.1 '{label}' 행을 찾지 못함")


def fetch_h41():
    raw = get(H41_URL)
    txt = clean_html(raw)
    return {
        "date": h41_date(txt),
        "walcl": h41_value(txt, "Reserve Bank credit"),
        "rrp": h41_value(txt, "Reverse repurchase agreements"),
    }


# ---------- 3. 미 10년 실질금리 (재무부) ----------
def parse_real_table(html):
    col = None
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = [clean_html(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S | re.I)]
        if col is None:
            for i, c in enumerate(cells):
                if re.search(r"10\s*Yr", c, re.I):
                    col = i
                    break
            continue
        if cells and col < len(cells):
            m = re.match(r"(\d{2})/(\d{2})/(\d{4})", cells[0])
            if m:
                v = to_float(cells[col])
                if v is not None:
                    out[f"{m.group(3)}-{m.group(1)}-{m.group(2)}"] = v
    return out


def fetch_real10():
    """[(날짜, 값)] 오름차순. 이번 달과 지난달 페이지를 합친다."""
    today = datetime.datetime.now(KST).date()
    last_month = today.replace(day=1) - datetime.timedelta(days=1)
    res = {}
    for d in (today, last_month):
        res.update(parse_real_table(get(REAL_URL.format(d.strftime("%Y%m")))))
    return sorted(res.items())


# ---------- 누적·저장 ----------
def load_hist():
    return json.loads(HIST.read_text(encoding="utf-8")) if HIST.exists() else []


def build():
    tga = fetch_tga()
    h = fetch_h41()
    if not h["date"]:
        h["date"] = datetime.datetime.now(KST).date().isoformat()
        print("H.4.1 기준일 파싱 실패 - 오늘 날짜로 저장")

    tga_on = [d for d in sorted(tga) if d <= h["date"]]
    if not tga_on:
        raise RuntimeError("H.4.1 기준일 이전의 TGA 값이 없음")
    tga_val = tga[tga_on[-1]]
    print(f"H.4.1 {h['date']}: 연준자산 {h['walcl']:.1f} / 역레포 {h['rrp']:.1f} / "
          f"TGA({tga_on[-1]}) {tga_val:.1f} (십억달러) - 육안 대조용")

    hist = [x for x in load_hist() if x["date"] != h["date"]]
    hist.append({
        "date": h["date"],
        "walcl": round(h["walcl"], 1),
        "rrp": round(h["rrp"], 1),
        "tga": round(tga_val, 1),
    })
    hist.sort(key=lambda x: x["date"])
    hist = hist[-60:]
    HIST.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")

    series = [{
        "date": x["date"],
        "net": round(x["walcl"] - x["tga"] - x["rrp"], 1),
        "walcl": x["walcl"],
        "tga": x["tga"],
        "rrp": x["rrp"],
    } for x in hist]

    latest = series[-1]
    base_idx = -5 if len(series) >= 5 else 0
    base = series[base_idx]
    weeks = len(series) - 1 + base_idx + 1 if base_idx == 0 else 4
    chg = round(latest["net"] - base["net"], 1)
    direction = "증가" if chg > 0 else "감소" if chg < 0 else "보합"
    trend = direction if weeks >= 4 else f"{direction} ({weeks}주 누적 중)" if weeks > 0 else "데이터 누적 중"

    real10 = {"date": None, "val": None, "chg1m": None}
    try:
        real = fetch_real10()
        if real:
            d, v = real[-1]
            prev = real[-21] if len(real) > 21 else (real[0] if len(real) > 1 else None)
            real10 = {
                "date": d,
                "val": round(v, 2),
                "chg1m": round(v - prev[1], 2) if prev else None,
            }
    except Exception as e:
        print("실질금리 수집 실패 - 실질금리만 비움:", e)

    macro = {
        "updated": datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "net": series[-12:],
        "net_latest": latest["net"],
        "net_chg4w": chg,
        "net_trend": trend,
        "real10": real10,
    }
    OUT.write_text("window.MACRO = " + json.dumps(macro, ensure_ascii=False, indent=1) + ";\n",
                   encoding="utf-8")
    print(f"macro.js 저장: 순유동성 {latest['net']} 십억달러 / 누적 {len(series)}주 / "
          f"추세 {trend} / 실질금리 {real10['val']}%")


def main():
    try:
        build()
    except Exception as e:
        print("거시 데이터 수집 실패 - 기존 macro.js 유지:", type(e).__name__, e)


if __name__ == "__main__":
    main()
