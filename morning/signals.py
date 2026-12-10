"""均線訊號掃描：突破確認・假突破過濾・跌破續跌出場。

訊號規則（scale2、scan_one 的判斷邏輯）、RSI、MACD 取自朋友製作的
「均線訊號掃描」工具（Streamlit 版），規則與參數原樣沿用，只做以下修改：
- 股票清單與均線天數改從 Google 試算表讀取（不在畫面上輸入）
- 股價改用 download_all() 一次下載的資料，和均線追蹤共用，不重複下載
- 輸出改成 JSON 格式的資料，給晨報網站顯示（原本是直接畫在 Streamlit 上）
- 晨報（早上自動執行）只用已收盤的資料；盤中手動掃描才包含今天未收盤的價格

規則摘要（每條均線各自判斷）：
- 收盤從均線下方站上均線 → 先買 50%
- 隔天收盤上漲 → 確認，放量加到 100%，未放量加到 75%
- 隔天沒漲但仍貼近均線（< 0.5%）→ 再等一天；其他情況 → 假突破出場
- 持有中收盤跌破均線且下跌 → 觀察，隔天續跌才賣出
注意：和均線追蹤不同，這裡用的是還原股價（Adj Close，扣除股利）。
"""
from datetime import date

import numpy as np
import pandas as pd

from .prices import closed_only
from .sheet import term

CHART_DAYS = 120  # 走勢圖顯示天數（和朋友工具相同）
STALE_DAYS = 5     # 最新資料超過幾天沒更新，或中間缺資料超過幾天，就不判斷


# ---------- 規則（朋友工具原樣沿用） ----------
def scale2(c, v, n, aux_pos=0.75, vw=10, vm=1.0, small=0.005):
    ma = c.rolling(n).mean()
    va = v.rolling(vw).mean().shift(1)
    above = c > ma
    ok = ma.shift(1).notna()
    up = (above & ~above.shift(1, fill_value=False) & ok).values
    below = (~above & ok).values
    ab = above.values
    cv, vv, vav, mv = c.values, v.values, va.values, ma.values
    state = np.zeros(len(c))
    pos = 0.0
    stage = None
    for i in range(1, len(c)):
        if stage == "up":
            if cv[i] > cv[i - 1]:
                pos = 1.0 if vv[i] > vm * vav[i] else aux_pos
                stage = None
            elif ab[i] and (cv[i] / mv[i] - 1) < small:
                stage = "up2"
            else:
                pos = 0.0
                stage = None
        elif stage == "up2":
            if cv[i] > cv[i - 1] and ab[i]:
                pos = 1.0 if vv[i] > vm * vav[i] else aux_pos
            else:
                pos = 0.0
            stage = None
        elif stage == "dn":
            if cv[i] < cv[i - 1]:
                pos = 0.0
            stage = None
        if stage is None:
            if pos == 0 and up[i]:
                pos, stage = 0.5, "up"
            elif pos > 0 and below[i] and cv[i] < cv[i - 1]:
                stage = "dn"
        state[i] = pos
    return pd.Series(state, index=c.index)


def calc_rsi(c, n=14):
    d = c.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


def calc_macd(c, fast=12, slow=26, sig=9):
    dif = c.ewm(span=fast, adjust=False).mean() - c.ewm(span=slow, adjust=False).mean()
    dea = dif.ewm(span=sig, adjust=False).mean()
    return dif, dea, dif - dea


def rsi_zone(v):
    if v >= 70:
        return "超買", "watch"
    if v <= 30:
        return "超賣", "hold"
    return "中性", "flat"


def scan_one(s, d, max_gap=STALE_DAYS):
    """單一股票：每條均線一列訊號，再加上 RSI、MACD（只顯示，不影響買賣規則）"""
    t = s["code"]
    c, v = d["Adj Close"].astype(float), d["Volume"].fillna(0).astype(float)
    has_vol = v.tail(60).sum() > 0
    last = c.index[-1]
    gap = int(c.index.to_series().diff().dt.days.tail(30).max())
    if (pd.Timestamp(date.today()) - last.tz_localize(None).normalize()).days > STALE_DAYS \
            or gap > max_gap:
        return {"code": t, "problem": f"{t} 資料過期或有缺口（最近 {last.date()}，最大間隔 {gap} 天）"}

    out = {"code": t, "name": s["name"], "close": round(float(c.iloc[-1]), 2),
           "chg": round(float((c.iloc[-1] / c.iloc[-2] - 1) * 100), 2),
           "date": last.date().isoformat(), "has_vol": bool(has_vol), "rows": [], "acts": []}
    for n in s["ma_days"]:
        ma = c.rolling(n).mean()
        row = {"ma": f"MA{n}", "days": n, "term": term(n)}
        if len(c) < n + 5 or pd.isna(ma.iloc[-1]):
            out["rows"].append({**row, "above": None, "dist": None, "tip": "資料不足", "kind": "flat"})
            continue
        above = c > ma
        sc = scale2(c, v, n, aux_pos=0.75 if has_vol else 1.0)
        pos, prev = sc.iloc[-1], sc.iloc[-2]
        day3 = sc.iloc[-3] == 0.5
        dist = (c.iloc[-1] / ma.iloc[-1] - 1) * 100
        dn_t = (not above.iloc[-1]) and c.iloc[-1] < c.iloc[-2]
        dn_y = (not above.iloc[-2]) and c.iloc[-2] < c.iloc[-3]
        tag = f"{t} MA{n}"
        if prev == 0 and pos == 0.5:
            tip, kind = "今日突破→先買50%，明天看續漲", "buy"
            out["acts"].append(("buy", f"{tag} 先買50%"))
        elif prev == 0.5 and pos == 0.5:
            tip, kind = "突破後仍貼近均線（<0.5%）→暫不判定，明天再看", "watch"
            out["acts"].append(("watch", f"{tag} 暫不判定"))
        elif prev == 0.5 and pos > 0.5:
            tip, kind = ("第3天" if day3 else "昨日突破，今日") + f"確認→持有{int(pos * 100)}%", "buy"
            out["acts"].append(("buy", f"{tag} 加碼到{int(pos * 100)}%"))
        elif prev == 0.5 and pos == 0:
            tip, kind = ("第3天仍未續漲→假突破，出場" if day3 else "昨日突破，今日假突破→出場"), "sell"
            out["acts"].append(("sell", f"{tag} 假突破出場"))
        elif prev > 0 and pos == 0:
            tip, kind = "昨日下跌，今日續跌→賣出", "sell"
            out["acts"].append(("sell", f"{tag} 續跌賣出"))
        elif pos > 0 and dn_t:
            tip, kind = "均線下方下跌→觀察，明天續跌才賣", "watch"
            out["acts"].append(("watch", f"{tag} 明天續跌才賣"))
        elif pos > 0 and dn_y and c.iloc[-1] >= c.iloc[-2]:
            tip, kind = "昨日下跌，今日反彈→續抱", "hold"
        elif pos == 0:
            tip, kind = "空手", "flat"
        else:
            tip, kind = f"持有{int(pos * 100)}%", "hold"
        out["rows"].append({**row, "above": bool(above.iloc[-1]), "dist": round(float(dist), 2),
                            "position": int(pos * 100), "tip": tip, "kind": kind})

    # 輔助指標（只顯示，不影響買賣規則）
    rsi = calc_rsi(c)
    dif, dea, hist = calc_macd(c)
    if dif.iloc[-1] > dea.iloc[-1] and dif.iloc[-2] <= dea.iloc[-2]:
        cross = "今日黃金交叉"
    elif dif.iloc[-1] < dea.iloc[-1] and dif.iloc[-2] >= dea.iloc[-2]:
        cross = "今日死亡交叉"
    else:
        cross = ""
    # 走勢圖資料（近 120 天）：收盤、各條均線、RSI、MACD，給明細頁畫圖用
    tail = c.index[-CHART_DAYS:]
    r2 = lambda ser: [None if pd.isna(x) else round(float(x), 2) for x in ser.loc[tail]]
    out["chart"] = {
        "dates": [d.date().isoformat() for d in tail],
        "close": r2(c),
        "ma": {f"MA{n}": r2(c.rolling(n).mean()) for n in s["ma_days"]},
        "rsi": r2(rsi), "dif": r2(dif), "dea": r2(dea), "hist": r2(hist),
    }
    out["ind"] = {
        "rsi": round(float(rsi.iloc[-1]), 1), "dif": round(float(dif.iloc[-1]), 2),
        "dea": round(float(dea.iloc[-1]), 2), "hist": round(float(hist.iloc[-1]), 2),
        "hist_grow": bool(abs(hist.iloc[-1]) > abs(hist.iloc[-2])), "cross": cross,
    }
    return out


def scan_all(stocks, data, intraday=False):
    """掃描試算表上全部啟用、有均線天數的股票。

    intraday=False（晨報）：只用已收盤的資料
    intraday=True（盤中手動掃描）：包含今天還沒收盤的價格
    """
    results, problems, total = [], [], 0
    for s in stocks:
        if not (s["enabled"] and s["ma_days"]):
            continue
        total += 1
        if s["code"] not in data:
            problems.append(f"{s['code']} 讀取失敗")
            continue
        d = data[s["code"]]
        if not intraday:
            d = closed_only(d, s["code"])
        d = d.dropna(subset=["Adj Close"])
        try:
            r = scan_one(s, d)
        except Exception as e:
            r = {"code": s["code"], "problem": f"{s['code']} 計算失敗：{type(e).__name__}: {e}"}
        if "problem" in r:
            problems.append(r["problem"])
        else:
            results.append(r)

    summary = {k: [x for r in results for (kind, x) in r["acts"] if kind == k]
               for k in ["buy", "sell", "watch"]}
    alerts = []
    for r in results:
        ind = r["ind"]
        zone, zcls = rsi_zone(ind["rsi"])
        if zone != "中性":
            alerts.append({"text": f"{r['code']} RSI {ind['rsi']:.0f} {zone}", "kind": zcls})
        if ind["cross"]:
            alerts.append({"text": f"{r['code']} MACD {ind['cross']}",
                           "kind": "buy" if "黃金" in ind["cross"] else "sell"})
    summary["indicators"] = alerts
    for r in results:
        r["acts"] = [{"kind": k, "text": x} for k, x in r["acts"]]
        print(f"  {r['code']}：" + "、".join(f"{row['ma']} {row['tip']}" for row in r["rows"]))
    return {"status": "ok", "mode": "盤中" if intraday else "收盤",
            "total": total, "scanned": len(results),
            "summary": summary, "results": results, "problems": problems}
