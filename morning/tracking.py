"""均線追蹤區塊：計算距離 → 套用狀態機 → 寫回試算表（交接報告書 3.2、第 6 節休市判斷）。"""
from .prices import latest_tw_trading_day, ma_metrics
from .state import next_state, load_state, save_state


def build_ma_tracking(watchlist, stocks, write=True):
    """回傳 (晨報區塊資料, 錯誤訊息清單)"""
    trading_day = latest_tw_trading_day()
    state = load_state()
    last = state.get("last_trading_day", "")
    # 有新的交易日才跑狀態機；週末、假日隔天不重複套用
    is_new = trading_day > last
    print(f"台股最近交易日 {trading_day}，上次處理 {last or '（無）'} → "
          f"{'執行狀態機' if is_new else '休市，不更新狀態'}")

    items, errors = [], []
    for s in stocks:
        if not (s["enabled"] and s["sma_days"]):
            continue
        try:
            m = ma_metrics(s["code"], s["sma_days"])
        except Exception as e:
            errors.append(f"{s['code']} {s['name']}：股價取得失敗（{e}）")
            continue

        old = s["state"]
        start = s["start_date"]
        if is_new:
            new, reason = next_state(old, m["distance"])
            if new == "追蹤中" and old != "追蹤中":
                start = m["date"]                     # 開始追蹤：記下日期
            new_start = start if new == "追蹤中" else ""   # 離開追蹤：清空
            if new != old:
                watchlist.update(s["row"], "追蹤狀態", new)
            if new_start != s["start_date"]:
                watchlist.update(s["row"], "追蹤開始日", new_start)
            # 追蹤中要播報；剛跌破 −3% 的當天最後播報一次
            show = new == "追蹤中" or (old == "追蹤中" and new == "未追蹤")
        else:
            new, reason = old, ""
            show = old == "追蹤中"
        print(f"  {s['code']} {s['name']}：距離 {m['distance']:+.2f}%，{old or '（空白）'} → {new}")

        if show:
            start = start or m["date"]
            items.append({
                "code": s["code"], "name": s["name"],
                "close": m["close"], "sma_days": s["sma_days"], "sma": m["sma"],
                "distance": m["distance"],
                "volume_lots": m["volume_lots"], "volume_ratio": m["volume_ratio"],
                "state": new, "start_date": start,
                "days_tracked": sum(1 for d in m["trading_dates"] if d >= start),
                "reason": reason,
            })

    if is_new and write:
        state["last_trading_day"] = trading_day
        save_state(state)

    return {"status": "ok", "data_date": trading_day, "is_new_trading_day": is_new,
            "items": items}, errors
