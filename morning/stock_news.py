"""自選股利多／利空消息（交接報告書 3.3）。

【擴充】自選股增加到 45 支以上，全部抓新聞會跑太久，所以 main.py 只把
「均線追蹤中」或「今天有均線訊號」的股票傳進來（追蹤期間每天都會抓新聞）。
- 台股用中文 Google News 搜尋「名稱 代號」；美股等用英文搜尋，摘要仍由 Gemini 寫成中文
- 指數（^IXIC）與期貨（GC=F）不是公司，沒有個股消息，跳過
"""
import re
from difflib import SequenceMatcher

from .news import google_news, fetch_text
from .prices import is_tw
from .ai import ask_gemini, PROMPT_STOCK, StockJudgement

# 標題含這些字樣的是資料頁或論壇，不是新聞
EXCLUDE = ["個股概覽", "股市爆料", "零股排行榜", "三大法人", "當日個股", "爆料同學會"]
# 【實作時新增】網址含這些字樣的是論壇或討論區（例如 cmoney.tw/forum），不是新聞
EXCLUDE_URL = ["/forum/", "ptt.cc", "mobile01.com", "dcard.tw"]
PER_STOCK = 5
CANDIDATES = 8          # 先多取幾則候選，排除論壇後仍能湊到 5 則
TEXT_LIMIT = 2000
SIMILAR = 0.5           # 摘要相似度門檻：實測同一事件 0.64，不同事件 0.1–0.2


def key_numbers(text):
    """摘要裡的「關鍵數字」：有小數點或 3 位數以上的數字（例如 56.83、57.58、1200），
    排除年份。月份、日期這類 1–2 位數太常見，不算。"""
    nums = set(re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")))
    return {n for n in nums if ("." in n or len(n) >= 3) and not re.fullmatch(r"20\d\d", n)}


def same_event(a, b):
    """【實作時新增】兩則摘要是否描述同一事件：
    - 文字相似度 ≥ 0.5，或
    - 有相同的關鍵數字（實測：3 則台玻「11 月營收 56.83 億元」的報導，用字不同、
      相似度不到 0.5，但都寫了 56.83 這個數字）"""
    return (SequenceMatcher(None, a, b).ratio() >= SIMILAR
            or bool(key_numbers(a) & key_numbers(b)))


def build_stock_news(stocks):
    # 1–3. 搜尋「名稱 代號」→ 過濾非新聞頁面 → 抓原文 → 排除論壇網址，每支取前 5 則
    entries = []
    for s in stocks:
        if not s["enabled"] or s["code"].startswith("^") or s["code"].endswith("=F"):
            continue
        lang = "zh" if is_tw(s["code"]) else "en"
        found = [it for it in google_news(f"{s['name']} {s['code']}", lang)
                 if not any(w in it["title"] for w in EXCLUDE)][:CANDIDATES]
        kept = []
        for it in found:
            it["url"], it["text"], it["fetch_msg"] = fetch_text(it["link"])
            if it["url"] and any(w in it["url"] for w in EXCLUDE_URL):
                continue
            kept.append(it)
            if len(kept) == PER_STOCK:
                break
        print(f"  {s['code']} {s['name']}：{len(kept)} 則"
              f"（原文 {sum(1 for it in kept if it['text'])} 則）")
        entries += [(s, it) for it in kept]
    if not entries:
        return {"status": "ok", "items": []}

    # 4. Gemini 一次判斷所有自選股的新聞
    blocks = "\n\n".join(
        f"### 新聞 {i}\n目標股票：{s['name']}（{s['code']}）\n標題：{it['title']}\n"
        f"媒體：{it['source']}\n內容：{it['text'][:TEXT_LIMIT] or '（無原文，只有標題）'}"
        for i, (s, it) in enumerate(entries, 1))
    resp = ask_gemini(PROMPT_STOCK.format(blocks=blocks), list[StockJudgement])
    judged = {j.id: j for j in resp.parsed if 1 <= j.id <= len(entries)}
    counts = {}
    for i, j in judged.items():
        key = "台股" if is_tw(entries[i - 1][0]["code"]) else "其他"
        counts.setdefault(key, {}).setdefault(j.sentiment, 0)
        counts[key][j.sentiment] += 1
    print(f"  判斷結果：{counts}")

    # 5. 合併同一事件：同一支股票相同 event_id 只留一則
    groups = {}
    for i in sorted(judged):
        j = judged[i]
        if j.sentiment not in ("利多", "利空"):      # 6. 只顯示利多與利空
            continue
        s, _ = entries[i - 1]
        groups.setdefault((s["code"], j.event_id), []).append(i)
    groups = list(groups.values())

    # 【實作時新增】程式第二道防線：Gemini 給了不同 event_id，但同一支股票、
    # 同方向、摘要高度相似（或有相同關鍵數字）的，也視為同一事件合併
    merged = []
    for ids in groups:
        code, j = entries[ids[0] - 1][0]["code"], judged[ids[0]]
        for m in merged:
            other = judged[m[0]]
            if (entries[m[0] - 1][0]["code"] == code and other.sentiment == j.sentiment
                    and same_event(other.summary, j.summary)):
                m += ids
                break
        else:
            merged.append(list(ids))

    items = []
    for ids in merged:
        ids.sort()
        rep = next((i for i in ids if entries[i - 1][1]["text"]), ids[0])   # 優先保留依原文整理的
        s, it = entries[rep - 1]
        j = judged[rep]
        items.append({
            "code": s["code"], "name": s["name"], "sentiment": j.sentiment,
            "summary": j.summary, "reason": j.reason,
            "source": it["source"], "url": it["url"] or it["link"],
            "basis": "原文" if it["text"] else "標題",
            "duplicates": len(ids) - 1,
        })
    return {"status": "ok", "items": items}
