"""股價：美股指數、台股均線與成交量（交接報告書 3.1、3.2）。數字全部由這裡計算。"""
from datetime import datetime, time
from zoneinfo import ZoneInfo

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


def latest_tw_trading_day():
    """用加權指數判斷台股最近一個已收盤的交易日"""
    return history("^TWII", "1mo", TPE, TW_CLOSE).index[-1].date().isoformat()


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


def ma_metrics(code, n):
    """計算均線相關數字（交接報告書 3.2）

    distance = (收盤 − SMA_N) / SMA_N × 100%
    成交量：yfinance 單位是「股」，÷ 1000 換成「張」
    量比 = 最近交易日成交量 ÷ 近 20 日（含最近交易日）平均量
    """
    period = "6mo" if n <= 100 else "2y"
    df, last_err = None, None
    for symbol in tw_symbols(code):
        try:
            df = history(symbol, period, TPE, TW_CLOSE)
            break
        except Exception as e:
            last_err = e
    if df is None:
        raise last_err
    if len(df) < max(n, 20):
        raise ValueError(f"資料只有 {len(df)} 筆，不足以計算 {n} 日均線")

    close = float(df["Close"].iloc[-1])
    sma = float(df["Close"].tail(n).mean())
    volume = float(df["Volume"].iloc[-1])
    avg20 = float(df["Volume"].tail(20).mean())
    return {
        "date": df.index[-1].date().isoformat(),
        "close": round(close, 2),
        "sma": round(sma, 2),
        # 狀態機也用這個四捨五入後的值判斷，確保畫面上的數字和判斷結果一致
        "distance": round((close - sma) / sma * 100, 2),
        "volume_lots": round(volume / 1000),
        "volume_ratio": round(volume / avg20, 2) if avg20 else None,
        "trading_dates": [d.date().isoformat() for d in df.index],
    }
