"""把每天的晨報資料（JSON）轉成靜態網站。

用法：
    python scripts/build_site.py                      # 讀 data/reports/，輸出到 _site/
    python scripts/build_site.py --data data/sample   # 用範例資料預覽

輸出：
    _site/index.html                首頁：最新一期晨報＋歷史列表
    _site/YYYY-MM-DD.html           每一期的晨報（上半：接近均線名單＋訊號摘要；下半：重點新聞）
    _site/signals-YYYY-MM-DD.html   均線訊號明細（走勢圖只有最新一期有）
    _site/news-YYYY-MM-DD.html      全部新聞（分類）
    _site/style.css                 樣式

盤中手動偵測（scripts/scan.py → data/scan.json）若比最新一期晨報新，
最新一期的訊號摘要與明細會改用盤中結果，並標示偵測時間。
"""
import argparse
import re
import json
import shutil
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/sundiannn/stocks"
SCAN_WORKFLOW = ROOT / ".github" / "workflows" / "scan.yml"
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


def short_name(s):
    """美股英文名稱去掉公司型態字尾：Apple Inc. → Apple、NVIDIA Corporation → NVIDIA"""
    return re.sub(r"[,]?\s+(Inc\.?|Corporation|Corp\.?|Holdings?|plc|N\.V\.|A/S|Ltd\.?|"
                  r"Incorporated|Company|Co\.)\b.*$", "", s or "").strip() or s


# ---------- 資料整理 ----------
def prepare(r):
    """在交給樣板前整理資料：排序、分組（不做任何數字計算）"""
    ma = r.get("ma_tracking", {})
    if ma.get("items"):
        # 依離均線距離由近到遠排序
        ma["items"].sort(key=lambda it: abs(it["distance"]))

    news = r.get("stock_news", {})
    # 利空排前面（持有中的股票，利空比利多更需要注意）
    news["sorted"] = sorted(news.get("items", []), key=lambda it: it["sentiment"] != "利空")
    groups = {}
    for it in news["sorted"]:
        groups.setdefault((it["sentiment"], it["code"], it["name"]), []).append(it)
    news["groups"] = [{"sentiment": s, "code": c, "name": n, "items": items}
                      for (s, c, n), items in groups.items()]
    return r


def load_reports(data_dir):
    reports = []
    for p in sorted(Path(data_dir).glob("????-??-??.json")):
        reports.append(prepare(json.loads(p.read_text(encoding="utf-8"))))
    return reports  # 依日期由舊到新


def build(data_dir, out_dir, chart_file, scan_file):
    reports = load_reports(data_dir)
    if not reports:
        raise SystemExit(f"在 {data_dir} 找不到晨報資料")

    env = Environment(loader=FileSystemLoader(ROOT / "templates"),
                      autoescape=select_autoescape())
    env.filters.update(num=fmt_num, pct=fmt_pct, updown=updown, cdate=fmt_date, short=short_name)
    tpl = env.get_template("report.html")
    tpl_signals = env.get_template("signals.html")
    tpl_news = env.get_template("news.html")
    scan_url = f"{REPO}/actions/workflows/scan.yml" if SCAN_WORKFLOW.exists() else None

    # 走勢圖資料只有最新一份，日期相同的那一期才顯示
    charts = {}
    if Path(chart_file).exists():
        c = json.loads(Path(chart_file).read_text(encoding="utf-8"))
        charts = {c["date"]: c["charts"]}

    out = Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy(ROOT / "static" / "style.css", out / "style.css")

    # 盤中手動偵測（data/scan.json）比最新一期晨報還新 → 最新一期的訊號區改用盤中結果
    # 隔天早上新晨報產生後，scan.json 就比較舊，自動回到晨報自己的收盤結果
    latest = reports[-1]
    if Path(scan_file).exists():
        scan = json.loads(Path(scan_file).read_text(encoding="utf-8"))
        if scan["generated_at"] > latest["generated_at"]:
            latest["signals"] = dict(scan["signals"], scanned_at=scan["generated_at"])
            charts[latest["date"]] = scan["charts"]
            print(f"訊號區使用盤中偵測結果（{scan['generated_at']}）")

    history = [r["date"] for r in reversed(reports)]   # 由新到舊

    for i, r in enumerate(reports):
        prev_date = reports[i - 1]["date"] if i > 0 else None
        next_date = reports[i + 1]["date"] if i + 1 < len(reports) else None
        html = tpl.render(r=r, is_index=False, history=history, scan_url=scan_url,
                          prev_date=prev_date, next_date=next_date)
        (out / f"{r['date']}.html").write_text(html, encoding="utf-8")
        (out / f"news-{r['date']}.html").write_text(tpl_news.render(r=r), encoding="utf-8")
        if r.get("signals", {}).get("status") == "ok":
            html = tpl_signals.render(r=r, charts=charts.get(r["date"], {}))
            (out / f"signals-{r['date']}.html").write_text(html, encoding="utf-8")

    prev_date = reports[-2]["date"] if len(reports) > 1 else None
    html = tpl.render(r=latest, is_index=True, history=history, scan_url=scan_url,
                      prev_date=prev_date, next_date=None)
    (out / "index.html").write_text(html, encoding="utf-8")

    print(f"已產生 {len(reports)} 期晨報＋首頁 → {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "reports"))
    ap.add_argument("--out", default=str(ROOT / "_site"))
    ap.add_argument("--charts", default=str(ROOT / "data" / "charts.json"))
    ap.add_argument("--scan", default=str(ROOT / "data" / "scan.json"))
    args = ap.parse_args()
    build(args.data, args.out, args.charts, args.scan)
