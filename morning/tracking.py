"""均線追蹤區塊：計算距離 → 套用狀態機 → 寫回試算表（交接報告書 3.2、第 6 節休市判斷）。

休市判斷【實作時修正】：
交接報告書原本用「一個全域的上次處理交易日」判斷。實測發現 yfinance 各股票更新時間不同
（同一時間 0050 已有 11/30 收盤價，台積電與加權指數仍停在 11/27），用單一日期會讓
部分股票的狀態機被跳過或重複執行。因此改為「每支股票各自記錄上次處理的交易日」，
存在 data/state.json 的 processed 欄位：該股票最新資料日期比紀錄新，才套用狀態機。
"""
from .prices import ma_metrics
from .state import next_state, load_state, save_state


def build_ma_tracking(watchlist, stocks, write=True):
    """回傳 (晨報區塊資料, 錯誤訊息清單)"""
    state = load_state()
    processed = state.setdefault("processed", {})   # {股票代號: 上次處理的交易日}

    items, errors, dates, any_new = [], [], [], False
    for s in stocks:
        if not (s["enabled"] and s["sma_days"]):
            continue
        try:
            m = ma_metrics(s["code"], s["sma_days"])
        except Exception as e:
            errors.append(f"{s['code']} {s['name']}：股價取得失敗（{e}）")
            continue
        dates.append(m["date"])

        old = s["state"]
        start = s["start_date"]
        last = processed.get(s["code"], "")
        is_new = m["date"] > last                    # 這支股票有新的交易日資料
        if is_new:
            any_new = True
            new, reason = next_state(old, m["distance"])
            if new == "追蹤中" and old != "追蹤中":
                start = m["date"]                     # 開始追蹤：記下日期
            new_start = start if new == "追蹤中" else ""   # 離開追蹤：清空
            if new != old:
                watchlist.update(s["row"], "追蹤狀態", new)
            if new_start != s["start_date"]:
                watchlist.update(s["row"], "追蹤開始日", new_start)
            processed[s["code"]] = m["date"]
            # 追蹤中要播報；剛跌破 −3% 的當天最後播報一次
            show = new == "追蹤中" or (old == "追蹤中" and new == "未追蹤")
        else:
            new, reason = old, ""
            show = old == "追蹤中"
        print(f"  {s['code']} {s['name']}：{m['date']} 距離 {m['distance']:+.2f}%，"
              f"{old or '（空白）'} → {new}{'' if is_new else '（無新資料，不更新）'}")

        if show:
            start = start or m["date"]
            items.append({
                "code": s["code"], "name": s["name"], "date": m["date"],
                "close": m["close"], "sma_days": s["sma_days"], "sma": m["sma"],
                "distance": m["distance"],
                "volume_lots": m["volume_lots"], "volume_ratio": m["volume_ratio"],
                "state": new, "start_date": start,
                "days_tracked": sum(1 for d in m["trading_dates"] if d >= start),
                "reason": reason,
            })

    if any_new and write:
        save_state(state)

    return {"status": "ok", "data_date": max(dates) if dates else None,
            "is_new_trading_day": any_new, "items": items}, errors
