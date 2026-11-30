"""自選股利多／利空消息（交接報告書 3.3）。"""
from .news import google_news, fetch_text
from .ai import ask_gemini, PROMPT_STOCK, StockJudgement

# 標題含這些字樣的是資料頁或論壇，不是新聞
EXCLUDE = ["個股概覽", "股市爆料", "零股排行榜", "三大法人", "當日個股", "爆料同學會"]
PER_STOCK = 5
TEXT_LIMIT = 2000


def build_stock_news(stocks):
    # 1–2. 搜尋「名稱 代號」，過濾非新聞頁面，每支取前 5 則
    entries = []
    for s in stocks:
        if not s["enabled"]:
            continue
        found = [it for it in google_news(f"{s['name']} {s['code']}", "zh")
                 if not any(w in it["title"] for w in EXCLUDE)][:PER_STOCK]
        print(f"  {s['code']} {s['name']}：{len(found)} 則")
        entries += [(s, it) for it in found]
    if not entries:
        return {"status": "ok", "items": []}

    # 3. 抓原文
    for s, it in entries:
        it["url"], it["text"], it["fetch_msg"] = fetch_text(it["link"])
    ok = sum(1 for _, it in entries if it["text"])
    print(f"  原文抓取成功 {ok} / {len(entries)} 則")

    # 4. Gemini 一次判斷所有自選股的新聞
    blocks = "\n\n".join(
        f"### 新聞 {i}\n目標股票：{s['name']}（{s['code']}）\n標題：{it['title']}\n"
        f"媒體：{it['source']}\n內容：{it['text'][:TEXT_LIMIT] or '（無原文，只有標題）'}"
        for i, (s, it) in enumerate(entries, 1))
    resp = ask_gemini(PROMPT_STOCK.format(blocks=blocks), list[StockJudgement])
    judged = {j.id: j for j in resp.parsed if 1 <= j.id <= len(entries)}

    # 5. 合併同一事件：同一支股票相同 event_id 只留一則，優先保留依原文整理的
    groups = {}
    for i in sorted(judged):
        j = judged[i]
        if j.sentiment not in ("利多", "利空"):      # 6. 只顯示利多與利空
            continue
        s, _ = entries[i - 1]
        groups.setdefault((s["code"], j.event_id), []).append(i)

    items = []
    for (code, _), ids in groups.items():
        rep = next((i for i in ids if entries[i - 1][1]["text"]), ids[0])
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
