"""產生當日晨報資料：data/reports/YYYY-MM-DD.json

用法：
    python main.py              # 正式執行（會寫回試算表與 data/state.json）
    python main.py --dry-run    # 測試用：只讀不寫，不動試算表與 state.json

任何一個區塊失敗都不會中斷整份晨報，該區塊會標示 status=failed。
"""
import argparse
import json
import traceback
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from morning.prices import TPE, us_indices
from morning.sheet import open_sheet, Watchlist
from morning.tracking import build_ma_tracking
from morning.stock_news import build_stock_news
from morning.world_news import build_world_news

REPORT_DIR = Path(__file__).resolve().parent / "data" / "reports"


def failed(e):
    """把例外轉成晨報上的「今日資料取得失敗」"""
    traceback.print_exc()
    return {"status": "failed", "message": f"{type(e).__name__}: {e}"[:200]}


def run(section, fn, *args):
    print(f"\n=== {section} ===")
    try:
        return fn(*args)
    except Exception as e:
        return failed(e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="不寫回試算表與 state.json")
    args = ap.parse_args()
    load_dotenv()

    now = datetime.now(TPE)
    report = {"date": now.date().isoformat(), "generated_at": now.strftime("%Y-%m-%d %H:%M"),
              "sheet_errors": []}

    report["us_indices"] = run("隔夜美股", us_indices)

    # 試算表失敗時，均線與個股消息兩區都無法產生
    print("\n=== 讀取試算表 ===")
    try:
        watchlist = Watchlist(open_sheet(), write=not args.dry_run)
        stocks, errors = watchlist.read()
        report["sheet_errors"] += errors
        print(f"  {len(stocks)} 支股票，{len(errors)} 列格式錯誤")
    except Exception as e:
        watchlist, stocks = None, None
        sheet_fail = failed(e)

    if stocks is None:
        report["ma_tracking"] = sheet_fail
        report["stock_news"] = sheet_fail
    else:
        ma = run("均線追蹤", build_ma_tracking, watchlist, stocks, not args.dry_run)
        if isinstance(ma, tuple):
            ma, errors = ma
            report["sheet_errors"] += errors
        report["ma_tracking"] = ma
        report["stock_news"] = run("個股消息", build_stock_news, stocks)

    report["world_news"] = run("國際新聞", build_world_news)

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"{report['date']}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已寫入 {out}")
    for k in ["us_indices", "ma_tracking", "stock_news", "world_news"]:
        print(f"  {k}: {report[k]['status']}")


if __name__ == "__main__":
    main()
