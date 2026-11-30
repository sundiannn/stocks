"""新聞抓取、白名單、去重、抓原文（交接報告書 9.1、9.3，原樣沿用）。"""
import re, html, urllib.parse, feedparser
from datetime import datetime, timezone, timedelta
from difflib import SequenceMatcher

import requests, trafilatura
from googlenewsdecoder import gnewsdecoder

TW = timezone(timedelta(hours=8))
NOW = datetime.now(timezone.utc)


def google_news(query, lang):
    """用 Google News RSS 搜尋，回傳 24 小時內的新聞"""
    region = "hl=zh-TW&gl=TW&ceid=TW:zh-Hant" if lang == "zh" else "hl=en-US&gl=US&ceid=US:en"
    q = urllib.parse.quote(f"{query} when:1d")
    feed = feedparser.parse(f"https://news.google.com/rss/search?q={q}&{region}")
    items = []
    for e in feed.entries:
        if not e.get("published_parsed"):          # 少數項目沒有發布時間，直接跳過
            continue
        published = datetime(*e.published_parsed[:6], tzinfo=timezone.utc)
        if NOW - published > timedelta(hours=24):
            continue
        source = e.source.title if "source" in e else ""
        title = html.unescape(e.title.removesuffix(f" - {source}"))
        summary = html.unescape(re.sub(r"<[^>]+>", "", e.get("summary", "")).strip())
        items.append({"title": title, "source": source, "link": e.link,
                      "published": published, "summary": summary})
    return items


def dedupe(items, threshold=0.8):
    kept = []
    for it in items:
        if all(SequenceMatcher(None, it["title"], k["title"]).ratio() < threshold for k in kept):
            kept.append(it)
    return kept


WHITELIST = [
    "Reuters", "Bloomberg", "CNBC", "Wall Street Journal", "WSJ", "Financial Times",
    "New York Times", "纽约时报", "Washington Post", "Associated Press", "AP News",
    "Axios", "BBC", "NPR", "CBS News", "Al Jazeera", "DW.com", "Nikkei", "TechCrunch",
    "The Verge", "Tom's Hardware", "DIGITIMES", "Investor's Business Daily",
    "經濟日報", "工商時報", "中央社", "聯合新聞網", "UDN", "鉅亨", "自由財經",
    "科技新報", "TechNews", "數位時代", "中時", "TVBS",
]
BLACKLIST = ["鉅亨號"]


def trusted(source):
    s = source.lower()
    if any(b.lower() in s for b in BLACKLIST):
        return False
    return any(w.lower() in s for w in WHITELIST)


PAYWALL = ["bloomberg.com", "nytimes.com", "wsj.com", "ft.com"]
BOT_WORDS = ["not a robot", "captcha", "enable javascript", "access denied"]


def fetch_text(link):
    """回傳 (真正網址, 正文, 狀態說明)"""
    try:
        d = gnewsdecoder(link, interval=1)
    except Exception as e:
        return None, "", f"轉址解析失敗：{e}"
    if not (d.get("success") or d.get("status")):
        return None, "", "轉址解析失敗"
    url = d["decoded_url"]
    if any(p in url for p in PAYWALL):
        return url, "", "付費牆媒體，略過"
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    except Exception as e:
        return url, "", f"下載失敗：{e}"
    if r.status_code != 200:
        return url, "", f"HTTP {r.status_code}"
    r.encoding = r.apparent_encoding
    text = trafilatura.extract(r.text) or ""
    if len(text) < 300:
        return url, "", "正文太短"
    if any(w in text[:500].lower() for w in BOT_WORDS):
        return url, "", "被防爬蟲擋下"
    return url, text, "成功"
