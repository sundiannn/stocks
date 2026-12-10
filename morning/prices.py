"""股價：美股指數、台股均線與成交量（交接報告書 3.1、3.2）。數字全部由這裡計算。"""
import re
from datetime import datetime, time
from time import sleep
from zoneinfo import ZoneInfo

import pandas as pd
import twstock
import yfinance as yf

TPE = ZoneInfo("Asia/Taipei")
NY = ZoneInfo("America/New_York")
TW_CLOSE = time(14, 0)    # 台股 13:30 收盤，留緩衝
US_CLOSE = time(16, 30)   # 美股 16:00 收盤，留緩衝

US_INDICES = [
    ("那斯達克綜合指數", "^IXIC"),
    ("道瓊工業平均指數", "^DJI"),
    ("費城半導體指數", "^SOX"),
]


def history(symbol, period, tz, close_time):
    """抓日線並清理：
    - 去掉收盤價為空值的資料（yfinance 有時會多一筆空值）
    - 如果最後一筆是「今天」且還沒收盤，去掉（那是盤中價，不是收盤價）
    """
    df = yf.Ticker(symbol).history(period=period, auto_adjust=False)
    df = df.dropna(subset=["Close"])
    if df.empty:
        raise ValueError(f"{symbol} 沒有資料")
    now = datetime.now(tz)
    if df.index[-1].date() == now.date() and now.time() < close_time:
        df = df.iloc[:-1]
    if df.empty:
        raise ValueError(f"{symbol} 沒有已收盤的資料")
    return df


def us_indices():
    """三大美股指數：最近一個交易日的收盤價與漲跌幅（程式計算）"""
    items = []
    for name, symbol in US_INDICES:
        df = history(symbol, "1mo", NY, US_CLOSE)
        close, prev = df["Close"].iloc[-1], df["Close"].iloc[-2]
        items.append({
            "name": name,
            "symbol": symbol,
            "date": df.index[-1].date().isoformat(),
            "close": round(float(close), 2),
            "change_pct": round(float((close - prev) / prev * 100), 2),
        })
    return {"status": "ok", "items": items}


def stock_name(code):
    """用 twstock 內建代號表查中文名稱，查不到回傳 None"""
    info = twstock.codes.get(code)
    return info.name if info else None


def tw_symbols(code):
    """上市用 .TW、上櫃用 .TWO；代號表查不到（新股）就兩個都試"""
    info = twstock.codes.get(code)
    if info and info.market == "上市":
        return [f"{code}.TW"]
    if info and info.market == "上櫃":
        return [f"{code}.TWO"]
    return [f"{code}.TW", f"{code}.TWO"]


# ---------------------------------------------------------------------------
# 【新增】自選股擴充到美股、指數、加密貨幣、期貨後，改成「一次批次下載全部」
# （45 支以上一支一支抓容易被 Yahoo 限流，作法參考朋友的均線訊號掃描工具）
# ---------------------------------------------------------------------------
UTC = ZoneInfo("UTC")
INDEX_NAMES = {   # 指數、加密貨幣、期貨沒有中文名稱，直接指定
    "^IXIC": "那斯達克", "^SOX": "費半", "^GSPC": "S&P 500", "^DJI": "道瓊",
    "BTC-USD": "比特幣", "GC=F": "黃金期貨",
}


def is_tw(code):
    """台股代號：4–6 位數字，可能帶一個英文字母（例如 00631L）"""
    return re.fullmatch(r"\d{4,6}[A-Z]?", code) is not None


def market(code):
    if is_tw(code):
        return "TW"
    if code.endswith("-USD"):
        return "CRYPTO"
    return "US"


# 各市場「今天這根 K 線算收盤了沒」的判斷：(時區, 收盤時間)
# 加密貨幣 24 小時交易，Yahoo 以 UTC 日期切日線，當天的那根一律視為未收盤
CLOSE_RULE = {"TW": (TPE, TW_CLOSE), "US": (NY, US_CLOSE), "CRYPTO": (UTC, time(23, 59, 59))}


def display_name(code):
    """台股用 twstock 查中文名，其他用內建表或 Yahoo 的英文簡稱"""
    if is_tw(code):
        return stock_name(code)
    if code in INDEX_NAMES:
        return INDEX_NAMES[code]
    try:
        return yf.Ticker(code).info.get("shortName") or code
    except Exception:
        return code


def _extract(raw, symbol):
    """從批次下載結果取出單一股票，並去掉收盤價為空值的資料（取自朋友工具，略作修改）"""
    if raw is None or raw.empty:
        return None
    if isinstance(raw.columns, pd.MultiIndex):
        if symbol in raw.columns.get_level_values(0):
            d = raw[symbol]
        elif symbol in raw.columns.get_level_values(1):
            d = raw.xs(symbol, axis=1, level=1)
        else:
            return None
    else:
        d = raw
    d = _fill_missing_close(d.dropna(how="all"), symbol)
    d = d.dropna(subset=["Close"])
    return d if len(d) >= 5 else None


def _fill_missing_close(d, symbol):
    """【實作時新增】Yahoo 台股日線常出現「有開高低和成交量、但收盤價是空值」的資料
    （實測 2026-12-10 的 2330、1802 都是這樣，隔天早上仍未補上）。
    這時改用當天最後一根「小時 K 線」的收盤價補上；還原收盤價依前一天的還原比例換算。
    只處理最近 3 筆，補不到就維持空值（之後會被去掉）。
    """
    tail = d.tail(3)
    missing = tail.index[tail["Close"].isna() & tail["Open"].notna()]
    if len(missing) == 0:
        return d
    try:
        h = yf.Ticker(symbol).history(period="5d", interval="1h", auto_adjust=False)
        last_close = h["Close"].dropna().groupby(h.index.date).last()
    except Exception:
        return d
    d = d.copy()
    for ts in missing:
        if ts.date() in last_close.index:
            close = float(last_close[ts.date()])
            prev = d.loc[:ts].iloc[:-1].dropna(subset=["Close"])
            ratio = float(prev["Adj Close"].iloc[-1] / prev["Close"].iloc[-1]) if len(prev) else 1.0
            d.loc[ts, "Close"] = close
            d.loc[ts, "Adj Close"] = close * ratio
            print(f"  {symbol} {ts.date()} 日線收盤價是空值，改用小時線收盤價 {close:g} 補上")
    return d


def download_all(codes, start="2022-01-01"):
    """一次下載全部股票的日線（不還原股價，另外附 Adj Close 還原收盤價）。

    回傳 ({代號: DataFrame}, {代號: 錯誤訊息})。
    批次抓不到的再一支一支重試；台股代號查不到上市或上櫃時 .TW、.TWO 都試。
    """
    first = {c: (tw_symbols(c)[0] if is_tw(c) else c) for c in codes}
    try:
        raw = yf.download(sorted(set(first.values())), start=start, auto_adjust=False,
                          progress=False, group_by="ticker", threads=False)
    except Exception:
        raw = None
    data, errors = {}, {}
    for c in codes:
        d = _extract(raw, first[c])
        if d is None:
            for symbol in (tw_symbols(c) if is_tw(c) else [c]):
                sleep(1)
                try:
                    d = _extract(yf.download(symbol, start=start, auto_adjust=False,
                                             progress=False), symbol)
                except Exception:
                    d = None
                if d is not None:
                    break
        if d is None:
            errors[c] = "Yahoo 沒有回傳資料（代號錯誤或被限流）"
        else:
            data[c] = d
    return data, errors


def closed_only(df, code):
    """去掉「今天還沒收盤」的那一筆（晨報只用已收盤的資料）"""
    tz, close_time = CLOSE_RULE[market(code)]
    now = datetime.now(tz)
    if len(df) and df.index[-1].date() == now.date() and now.time() < close_time:
        df = df.iloc[:-1]
    return df


def ma_metrics(df, n, code):
    """計算均線相關數字（交接報告書 3.2）。df 是 closed_only 處理過的日線。

    distance = (收盤 − SMA_N) / SMA_N × 100%
    成交量：台股 yfinance 單位是「股」，÷ 1000 換成「張」；其他市場維持原單位
    量比 = 最近交易日成交量 ÷ 近 20 日（含最近交易日）平均量
    """
    if len(df) < max(n, 20):
        raise ValueError(f"資料只有 {len(df)} 筆，不足以計算 {n} 日均線")

    close = float(df["Close"].iloc[-1])
    sma = float(df["Close"].tail(n).mean())
    volume = float(df["Volume"].iloc[-1])
    avg20 = float(df["Volume"].tail(20).mean())
    tw = is_tw(code)
    return {
        "date": df.index[-1].date().isoformat(),
        "close": round(close, 2),
        "sma": round(sma, 2),
        # 狀態機也用這個四捨五入後的值判斷，確保畫面上的數字和判斷結果一致
        "distance": round((close - sma) / sma * 100, 2),
        "volume": round(volume / 1000) if tw else round(volume),
        "volume_unit": "張" if tw else "",
        "volume_ratio": round(volume / avg20, 2) if avg20 else None,
        "trading_dates": [d.date().isoformat() for d in df.index],
    }
