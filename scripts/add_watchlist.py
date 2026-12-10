"""一次性工具：把一批股票與均線天數加進試算表「自選股」。

- 已經在表上的股票：均線天數取聯集（原本的均線保留），追蹤狀態轉成多均線格式
- 不在表上的股票：新增一列，名稱自動查好
重複執行不會重複新增。

用法：python scripts/add_watchlist.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from morning.prices import display_name
from morning.sheet import open_sheet, parse_days, parse_per_ma, format_per_ma

WATCH = """
AAPL: 19, 58
NVDA: 24
MSFT: 25, 76
TSLA: 24, 53
GOOGL: 26, 55, 89
AMZN: 19, 29, 47
META: 24, 69
INTC: 27
ORCL: 19, 30
AMD: 25, 32, 104
ARM: 20, 70
ADBE: 18, 25, 63
PLTR: 20
HOOD: 23, 62
ASML: 24, 51
NFLX: 23, 65
COST: 18, 56
NVO: 26, 57
MP: 24, 50
WDC: 25, 48
MU: 22, 49, 62
SNDK: 25, 55
RKLB: 25, 58
AAOI: 28, 51
MRVL: 25
QCOM: 17, 73
BTC-USD: 24, 54
COIN: 20, 63
CRCL: 27
MSTR: 21, 58
BJ: 23, 70
QID: 23
PSQ: 18, 60
DXD: 19
DOG: 24, 60
^IXIC: 29, 102
^SOX: 23, 58, 108
^GSPC: 23, 60
^DJI: 23
2330: 25, 64
2317: 18, 57
2382: 17, 57
3231: 20, 53
1802: 23, 58
GC=F: 28
"""


def main():
    load_dotenv(".env")
    ws = open_sheet()
    rows = ws.get_all_values()
    header = rows[0]
    col = {h: i for i, h in enumerate(header)}
    existing = {r[col["股票代號"]].strip().upper(): (i, r) for i, r in enumerate(rows[1:], start=2)}

    updates, new_rows = [], []
    for line in WATCH.strip().splitlines():
        code, days_text = line.split(":", 1)
        code, days = code.strip(), parse_days(days_text)
        if code in existing:
            row, r = existing[code]
            old_days = parse_days(r[col["均線天數"]]) or []
            merged = sorted(set(old_days) | set(days))
            # 舊的單一均線格式（例如「未追蹤」）轉成「20:未追蹤」
            states = parse_per_ma(r[col["追蹤狀態"]], old_days) or {}
            starts = parse_per_ma(r[col["追蹤開始日"]], old_days) or {}
            fill = lambda d: {n: d.get(n, "") for n in merged}
            for field, value in [("均線天數", ", ".join(map(str, merged))),
                                 ("追蹤狀態", format_per_ma(fill(states))),
                                 ("追蹤開始日", format_per_ma(fill(starts)))]:
                updates.append({"range": ws.cell(row, col[field] + 1).address,
                                "values": [[value]]})
            print(f"  更新 {code}：均線 {', '.join(map(str, merged))}")
        else:
            name = display_name(code) or ""
            r = [""] * len(header)
            r[col["股票代號"]] = code
            r[col["名稱"]] = name
            r[col["均線天數"]] = ", ".join(map(str, days))
            r[col["啟用"]] = "是"
            new_rows.append(r)
            print(f"  新增 {code} {name}：均線 {r[col['均線天數']]}")

    if updates:
        ws.batch_update(updates)
    if new_rows:
        # RAW：照原樣寫入，避免 0050、^IXIC 之類被試算表改格式
        ws.append_rows(new_rows, value_input_option="RAW")
    print(f"完成：更新 {len(updates) // 3} 支、新增 {len(new_rows)} 支")


if __name__ == "__main__":
    main()
