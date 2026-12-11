"""均線追蹤區塊：計算距離 → 套用狀態機 → 寫回試算表（交接報告書 3.2、第 6 節休市判斷）。

休市判斷【實作時修正】：
交接報告書原本用「一個全域的上次處理交易日」判斷。實測發現 yfinance 各股票更新時間不同
（同一時間 0050 已有 11/30 收盤價，台積電與加權指數仍停在 11/27），用單一日期會讓
部分股票的狀態機被跳過或重複執行。因此改為「每支股票各自記錄上次處理的交易日」，
存在 data/state.json 的 processed 欄位：該股票最新資料日期比紀錄新，才套用狀態機。

【擴充】一支股票有多條均線時，每條均線各自跑一次狀態機、各自記錄狀態與開始日。
美股、台股收盤時間不同，所以同一份晨報裡各股票的資料日期可能不一樣。
"""
from .prices import ma_metrics, closed_only
from .sheet import format_per_ma, term
from .state import next_state, load_state, save_state


def build_ma_tracking(watchlist, stocks, data, write=True):
    """data：download_all() 下載的 {代號: 日線}。回傳 (晨報區塊資料, 錯誤訊息清單)"""
    state = load_state()
    processed = state.setdefault("processed", {})   # {股票代號: 上次處理的交易日}

    items, errors, dates, any_new = [], [], [], False
    for s in stocks:
        if not (s["enabled"] and s["ma_days"]):
            continue
        if s["code"] not in data:
            continue                       # 下載失敗，main.py 已記錄錯誤
        df = closed_only(data[s["code"]], s["code"])
        last = processed.get(s["code"], "")
        states, starts = dict(s["states"]), dict(s["start_dates"])
        latest = None

        # 先算好每條均線，才能比較「其他均線在這條均線的上方還是下方」
        metrics = {}
        for n in s["ma_days"]:
            try:
                metrics[n] = ma_metrics(df, n, s["code"])
            except Exception as e:
                errors.append(f"{s['code']} {s['name']} MA{n}：{e}")

        for n, m in metrics.items():
            latest = m["date"]
            old, start = states[n], starts[n]
            is_new = m["date"] > last          # 這支股票有新的交易日資料
            if is_new:
                new, reason = next_state(old, m["distance"])
                if new == "追蹤中" and old != "追蹤中":
                    start = m["date"]           # 開始追蹤：記下日期
                states[n] = new
                starts[n] = start if new == "追蹤中" else ""   # 離開追蹤：清空
                # 追蹤中要播報；剛跌破 −3% 的當天最後播報一次
                show = new == "追蹤中" or (old == "追蹤中" and new == "未追蹤")
            else:
                new, reason = old, ""
                show = old == "追蹤中"
            print(f"  {s['code']} {s['name']} MA{n}：{m['date']} 距離 {m['distance']:+.2f}%，"
                  f"{old or '（空白）'} → {new}{'' if is_new else '（無新資料，不更新）'}")

            if show:
                start = start or m["date"]
                items.append({
                    "code": s["code"], "name": s["name"], "date": m["date"],
                    "close": m["close"], "sma_days": n, "term": term(n), "sma": m["sma"],
                    "distance": m["distance"],
                    "volume": m["volume"], "volume_unit": m["volume_unit"],
                    "volume_ratio": m["volume_ratio"],
                    "state": new, "start_date": start,
                    "days_tracked": sum(1 for d in m["trading_dates"] if d >= start),
                    "reason": reason,
                    # 同一支股票的其他均線，在這條均線的上方還是下方（程式比較 SMA 數值）
                    "others": [{"days": k, "sma": o["sma"],
                                "position": "上方" if o["sma"] > m["sma"] else "下方"}
                               for k, o in metrics.items() if k != n],
                })

        if latest is None:
            continue
        dates.append(latest)
        if latest > last:
            any_new = True
            processed[s["code"]] = latest
            new_state, new_start = format_per_ma(states), format_per_ma(starts)
            if new_state != format_per_ma(s["states"]):
                watchlist.update(s["row"], "追蹤狀態", new_state)
            if new_start != format_per_ma(s["start_dates"]):
                watchlist.update(s["row"], "追蹤開始日", new_start)

    if any_new and write:
        save_state(state)

    items.sort(key=lambda it: (it["state"] != "追蹤中", -it["distance"]))
    return {"status": "ok", "data_date": max(dates) if dates else None,
            "is_new_trading_day": any_new, "items": items}, errors
