"""盤中手動偵測：只跑「均線訊號掃描」，結果存到 data/scan.json。

由網站上的「⟳ 偵測（盤中）」按鈕觸發（GitHub Actions 的 scan.yml）。
靜態網站本身不能執行程式，所以按鈕是連到 GitHub 的 Run workflow；
workflow 跑完會重新產生網站，首頁的訊號摘要就換成這次的盤中結果。

用法：
    python scripts/scan.py     # 本機也可以直接跑（只讀試算表，不寫回）

和每天早上的晨報不同：
- 只讀試算表，不寫回，也不動均線追蹤狀態（state.json）
- 使用「還沒收盤」的即時價格（intraday=True）
- 不抓新聞、不呼叫 Gemini
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

from morning.prices import TPE, download_all
from morning.sheet import open_sheet, Watchlist
from morning.signals import scan_all

SCAN_FILE = ROOT / "data" / "scan.json"


def main():
    load_dotenv()
    now = datetime.now(TPE)

    stocks, errors = Watchlist(open_sheet(), write=False).read()
    codes = [s["code"] for s in stocks if s["enabled"] and s["ma_days"]]
    print(f"試算表 {len(codes)} 支股票，{len(errors)} 列格式錯誤")

    data, dl_errors = download_all(codes)
    print(f"股價下載成功 {len(data)} 支，失敗 {len(dl_errors)} 支")

    signals = scan_all(stocks, data, intraday=True)
    charts = {r["code"]: r.pop("chart") for r in signals["results"]}

    SCAN_FILE.write_text(json.dumps({
        "date": now.date().isoformat(),
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "signals": signals,
        "charts": charts,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    s = signals["summary"]
    print(f"\n已寫入 {SCAN_FILE}")
    print(f"  買進 {len(s['buy'])}、出場 {len(s['sell'])}、觀察 {len(s['watch'])}，"
          f"讀取問題 {len(signals['problems'])}")


if __name__ == "__main__":
    main()
