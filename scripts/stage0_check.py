"""階段 0：確認執行環境（本機或 GitHub Actions）不會被資料來源擋下。

測試三件事：
1. Google News RSS 抓得到新聞
2. googlenewsdecoder 能把 Google News 轉址連結解析成真正網址
3. yfinance 抓得到美股指數與台股股價

全部成功 → 結束碼 0；任何一項失敗 → 結束碼 1（Actions 會顯示紅色叉叉）。
"""
import sys
import html
import platform
import urllib.parse
from datetime import datetime, timezone, timedelta

import feedparser
import yfinance as yf
from googlenewsdecoder import gnewsdecoder

NOW = datetime.now(timezone.utc)
results = {}


def google_news(query, lang):
    """沿用交接報告書第 9.1 節：用 Google News RSS 搜尋 24 小時內的新聞"""
    region = "hl=zh-TW&gl=TW&ceid=TW:zh-Hant" if lang == "zh" else "hl=en-US&gl=US&ceid=US:en"
    q = urllib.parse.quote(f"{query} when:1d")
    feed = feedparser.parse(f"https://news.google.com/rss/search?q={q}&{region}")
    items = []
    for e in feed.entries:
        if not e.get("published_parsed"):
            continue
        published = datetime(*e.published_parsed[:6], tzinfo=timezone.utc)
        if NOW - published > timedelta(hours=24):
            continue
        source = e.source.title if "source" in e else ""
        title = html.unescape(e.title.removesuffix(f" - {source}"))
        items.append({"title": title, "source": source, "link": e.link})
    return items, getattr(feed, "status", None)


print(f"執行環境：{platform.system()} / Python {platform.python_version()}")
print(f"執行時間（UTC）：{NOW:%Y-%m-%d %H:%M}\n")

# ---- 測試 1：Google News RSS ----
print("=== 測試 1：Google News RSS ===")
news = []
for query, lang in [("semiconductor OR TSMC OR chipmaker", "en"), ("半導體 OR 台積電", "zh")]:
    try:
        items, status = google_news(query, lang)
        print(f"[{lang}] HTTP {status}，24 小時內 {len(items)} 則")
        for it in items[:2]:
            print(f"    - [{it['source']}] {it['title']}")
        news += items
    except Exception as e:
        print(f"[{lang}] 失敗：{e}")
results["Google News RSS"] = len(news) > 0

# ---- 測試 2：googlenewsdecoder ----
print("\n=== 測試 2：googlenewsdecoder 轉址解析 ===")
ok = 0
for it in news[:3]:
    try:
        d = gnewsdecoder(it["link"], interval=1)
        if d.get("success") or d.get("status"):
            ok += 1
            print(f"    成功：{d['decoded_url'][:90]}")
        else:
            print(f"    失敗：{d.get('message', d)}")
    except Exception as e:
        print(f"    失敗：{e}")
print(f"3 則中成功 {ok} 則")
results["googlenewsdecoder"] = ok > 0

# ---- 測試 3：yfinance ----
print("\n=== 測試 3：yfinance ===")
yf_ok = True
for symbol in ["^IXIC", "^DJI", "^SOX", "2330.TW"]:
    try:
        df = yf.Ticker(symbol).history(period="1mo", auto_adjust=False)
        df = df.dropna(subset=["Close"])   # yfinance 有時會多一筆收盤價為空值的資料，去掉
        if df.empty:
            raise ValueError("沒有資料")
        last = df.index[-1].strftime("%Y-%m-%d")
        print(f"    {symbol:8} 最後交易日 {last}，收盤 {df['Close'].iloc[-1]:,.2f}（{len(df)} 筆）")
    except Exception as e:
        yf_ok = False
        print(f"    {symbol:8} 失敗：{e}")
results["yfinance"] = yf_ok

# ---- 總結 ----
print("\n=== 總結 ===")
for name, passed in results.items():
    print(f"{'✅' if passed else '❌'} {name}")
sys.exit(0 if all(results.values()) else 1)
