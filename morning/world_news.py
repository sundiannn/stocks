"""國際重要新聞（交接報告書第 4 節）：
按類別抓取 → 白名單過濾 → 去重 → Gemini 用標題評分 → 程式合併事件與挑選 → 抓原文 → Gemini 寫摘要
"""
import re

from .news import google_news, dedupe, trusted, fetch_text
from .ai import ask_gemini, PROMPT_SCORE, PROMPT_SUMMARY, NewsScore, NewsSummary

# 【2026/12/11 擴充】原本 AI 類直接搜 Nvidia，三類新聞大多被輝達佔走。
# 改為：AI 類拿掉 Nvidia、加入其他 AI 公司；半導體加入記憶體、設備與供應鏈；政策加入稀土、貿易休戰、232 條款。
# Google News RSS 每次搜尋最多回傳 100 則，關鍵字全塞在同一個搜尋裡會被非白名單媒體擠掉
# （實測候選從 83 則掉到 48 則），所以每類拆成幾組較小的搜尋。
# 新聞歸哪一類由 Gemini 評分時決定，不是看從哪個關鍵字抓到。
CATEGORY_QUERIES = {
    "AI": [
        ("en", 'OpenAI OR Anthropic OR "Google Gemini"'),
        ("en", '"Meta AI" OR "Microsoft AI" OR "AI model" OR "AI agent"'),
        ("zh", "人工智慧 OR 生成式AI"),
        ("zh", "AI代理 OR 大型語言模型"),
    ],
    "半導體": [
        ("en", "semiconductor OR TSMC OR chipmaker"),
        ("en", 'Samsung OR "SK Hynix" OR Micron OR ASML OR HBM'),
        ("en", '"chip supply chain" OR foundry'),
        ("zh", "半導體 OR 台積電"),
        ("zh", "聯發科 OR 記憶體 OR 先進封裝"),
        ("zh", "晶圓代工 OR 封測 OR 半導體供應鏈 OR AI伺服器 供應鏈"),
    ],
    "政策": [
        ("en", '"export controls" OR "CHIPS Act" OR tariffs chips'),
        ("en", '"rare earth" OR "trade truce" OR "Section 232"'),
        ("zh", "晶片 管制 OR 關稅 半導體"),
        ("zh", "出口管制 OR 美中貿易 OR 稀土"),
    ],
}
CATEGORIES = list(CATEGORY_QUERIES)
MIN_SCORE = 3       # 最低分門檻
PER_CATEGORY = 6    # 每類最多幾則（2026/12/11 由 4 改為 6）
MULTI_SOURCE = 3    # 幾家以上媒體報導加 1 分
TEXT_LIMIT = 3000


def is_chinese(s):
    """含中文字才算有翻譯（程式檢查 AI 是否遵守「一律繁體中文」）"""
    return bool(re.search(r"[一-鿿]", s or ""))


def summarize(selected, ids):
    """Gemini 階段 B：對指定編號的新聞寫摘要，回傳 {編號: NewsSummary}"""
    blocks = "\n\n".join(
        f"### 新聞 {i}\n標題：{selected[i - 1][1]['item']['title']}\n"
        f"媒體：{selected[i - 1][1]['item']['source']}\n"
        f"內容：{selected[i - 1][1]['text'][:TEXT_LIMIT] or '（無原文，只有標題）'}"
        for i in ids)
    resp = ask_gemini(PROMPT_SUMMARY.format(blocks=blocks), list[NewsSummary])
    return {s.id: s for s in resp.parsed if s.id in ids}


def build_world_news():
    # 4.1 抓取（每類中英文各幾組）
    raw = []
    for queries in CATEGORY_QUERIES.values():
        for lang, q in queries:
            raw += google_news(q, lang)
    # 4.2 先套白名單，再去重
    items = dedupe([it for it in raw if trusted(it["source"])])
    print(f"  抓到 {len(raw)} 則，白名單＋去重後 {len(items)} 則候選")
    if not items:
        return {"status": "ok", "categories": {c: [] for c in CATEGORIES}}

    # 4.3 Gemini 階段 A：用標題評分
    news_list = "\n".join(f"{i}. [{it['source']}] {it['title']}" for i, it in enumerate(items, 1))
    resp = ask_gemini(PROMPT_SCORE.format(news_list=news_list), list[NewsScore])
    scores = {s.id: s for s in resp.parsed if 1 <= s.id <= len(items)}
    print(f"  評分回傳 {len(scores)} / {len(items)} 則")

    # 4.4 程式：依 event_id 合併、多家報導加分、門檻、每類取前 4
    groups = {}
    for i, s in scores.items():
        groups.setdefault(s.event_id, []).append(i)
    picked = {c: [] for c in CATEGORIES}
    for ids in groups.values():
        best = max(ids, key=lambda i: (scores[i].score, -i))   # 組內最高分為代表
        s = scores[best]
        if s.category not in picked:
            continue
        sources = {items[i - 1]["source"] for i in ids}
        final = s.score + (1 if len(sources) >= MULTI_SOURCE else 0)
        if final < MIN_SCORE:
            continue
        picked[s.category].append({"item": items[best - 1], "score": final,
                                   "source_count": len(sources)})
    selected = []
    for c in CATEGORIES:
        picked[c].sort(key=lambda p: (-p["score"], -p["source_count"]))
        picked[c] = picked[c][:PER_CATEGORY]
        selected += [(c, p) for p in picked[c]]
    print("  入選：" + "、".join(f"{c} {len(picked[c])} 則" for c in CATEGORIES))
    if not selected:
        return {"status": "ok", "categories": {c: [] for c in CATEGORIES}}

    # 4.5 抓入選新聞的原文
    for _, p in selected:
        p["url"], p["text"], p["fetch_msg"] = fetch_text(p["item"]["link"])
    print(f"  原文抓取成功 {sum(1 for _, p in selected if p['text'])} / {len(selected)} 則")

    # 4.6 Gemini 階段 B：寫摘要。失敗時降級為只列標題與連結，不讓整區消失
    all_ids = list(range(1, len(selected) + 1))
    try:
        summaries = summarize(selected, all_ids)
        # 【實作時新增】程式檢查翻譯：標題或摘要沒有中文字的，只把那幾則重新請求一次
        retry = [i for i in all_ids
                 if i in summaries and not (is_chinese(summaries[i].title_zh)
                                            and is_chinese(summaries[i].summary))]
        if retry:
            print(f"  {len(retry)} 則沒有翻譯成中文，重新請求")
            fixed = summarize(selected, retry)
            summaries.update({i: s for i, s in fixed.items()
                              if is_chinese(s.title_zh) and is_chinese(s.summary)})
    except Exception as e:
        print(f"  摘要失敗：{e}")
        summaries = {}

    result = {c: [] for c in CATEGORIES}
    for i, (c, p) in enumerate(selected, 1):
        s = summaries.get(i)
        has_text = bool(p["text"])
        result[c].append({
            "title_zh": s.title_zh if s else p["item"]["title"],
            "summary": s.summary if s else "（AI 整理失敗，僅列標題與連結）",
            "why": s.why if s else "",
            # 【實作時修正】沒有原文就無從驗證標題，由程式直接設為 true，不交給 AI 判斷
            "supported": (s.supported if s else True) if has_text else True,
            "source": p["item"]["source"],
            "url": p["url"] or p["item"]["link"],
            "basis": "原文" if has_text else "標題",
            "source_count": p["source_count"],
        })
    return {"status": "ok", "categories": result}
