"""data/source/*.json -> data/news/<date>.js, latest.js (대시보드가 읽는 파일)"""
import json, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
src_dir, out = ROOT / "data/source", ROOT / "data/news"
out.mkdir(parents=True, exist_ok=True)
files = sorted(src_dir.glob("*.json"))
REQUIRED = ["date", "label", "ticker", "kr", "gl", "ec"]
for f in files:
    data = json.loads(f.read_text(encoding="utf-8"))
    missing = [k for k in REQUIRED if k not in data]
    if missing:
        raise SystemExit(f"{f.name}: 누락 키 {missing}")
    js = "window.NEWS = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n"
    (out / f"{f.stem}.js").write_text(js, encoding="utf-8")
    print("built", f.stem)
if files:
    (out / "latest.js").write_text((out / f"{files[-1].stem}.js").read_text(encoding="utf-8"), encoding="utf-8")
    print("latest ->", files[-1].stem)
