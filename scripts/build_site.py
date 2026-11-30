"""把每天的晨報資料（JSON）轉成靜態網站。

用法：
    python scripts/build_site.py                      # 讀 data/reports/，輸出到 _site/
    python scripts/build_site.py --data data/sample   # 用範例資料預覽

輸出：
    _site/index.html        首頁：最新一期晨報＋歷史列表
    _site/YYYY-MM-DD.html   每一期的晨報
    _site/style.css         樣式
"""
import argparse
import json
import shutil
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent.parent
WEEKDAYS = "一二三四五六日"


# ---------- 給樣板用的格式化函式 ----------
def fmt_num(x, digits=2):
    """數字加千分位：24358.75 → 24,358.75"""
    return f"{x:,.{digits}f}"


def fmt_pct(x):
    """帶正負號的百分比：0.82 → +0.82%"""
    return f"{x:+.2f}%"


def updown(x):
    """回傳 CSS class：台股習慣紅漲綠跌"""
    return "up" if x > 0 else "down" if x < 0 else "flat"


def fmt_date(s):
    """2026-12-01 → 12/1（二）"""
    d = date.fromisoformat(s)
    return f"{d.month}/{d.day}（{WEEKDAYS[d.weekday()]}）"


# ---------- 資料整理 ----------
def prepare(r):
    """在交給樣板前整理資料：排序、分組（不做任何數字計算）"""
    ma = r.get("ma_tracking", {})
    if ma.get("items"):
        # 依離均線距離由近到遠排序
        ma["items"].sort(key=lambda it: abs(it["distance"]))

    news = r.get("stock_news", {})
    groups = {}
    for it in news.get("items", []):
        groups.setdefault((it["code"], it["name"]), []).append(it)
    news["groups"] = [{"code": c, "name": n, "items": items} for (c, n), items in groups.items()]
    return r


def load_reports(data_dir):
    reports = []
    for p in sorted(Path(data_dir).glob("????-??-??.json")):
        reports.append(prepare(json.loads(p.read_text(encoding="utf-8"))))
    return reports  # 依日期由舊到新


def build(data_dir, out_dir):
    reports = load_reports(data_dir)
    if not reports:
        raise SystemExit(f"在 {data_dir} 找不到晨報資料")

    env = Environment(loader=FileSystemLoader(ROOT / "templates"),
                      autoescape=select_autoescape())
    env.filters.update(num=fmt_num, pct=fmt_pct, updown=updown, cdate=fmt_date)
    tpl = env.get_template("report.html")

    out = Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy(ROOT / "static" / "style.css", out / "style.css")

    history = [r["date"] for r in reversed(reports)]   # 由新到舊

    for i, r in enumerate(reports):
        prev_date = reports[i - 1]["date"] if i > 0 else None
        next_date = reports[i + 1]["date"] if i + 1 < len(reports) else None
        html = tpl.render(r=r, is_index=False, history=history,
                          prev_date=prev_date, next_date=next_date)
        (out / f"{r['date']}.html").write_text(html, encoding="utf-8")

    latest = reports[-1]
    prev_date = reports[-2]["date"] if len(reports) > 1 else None
    html = tpl.render(r=latest, is_index=True, history=history,
                      prev_date=prev_date, next_date=None)
    (out / "index.html").write_text(html, encoding="utf-8")

    print(f"已產生 {len(reports)} 期晨報＋首頁 → {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "reports"))
    ap.add_argument("--out", default=str(ROOT / "_site"))
    args = ap.parse_args()
    build(args.data, args.out)
