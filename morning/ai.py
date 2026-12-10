"""Gemini 呼叫（交接報告書 9.4）、輸出格式與 prompt（9.5、9.6）。"""
import os, time
from typing import Literal

from google import genai
from google.genai import types, errors
from pydantic import BaseModel

MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]   # 主力、備用

_client = None


def client():
    """第一次呼叫時才建立，避免沒有 API key 時整支程式一啟動就失敗"""
    global _client
    if _client is None:
        _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _client


_down = set()   # 這次執行中已確定無法使用的模型


def ask_gemini(prompt, schema, tries=3):
    """依序嘗試 MODELS；503/429 重試，仍失敗就換下一個模型。

    【實作時新增】某個模型重試 3 次都失敗後，記在 _down，這次執行的後續呼叫直接跳過，
    不再每次白等 20+40+60 秒（實測 3.8 Flash 連續多天 503，一份晨報因此多花 6–8 分鐘）。
    """
    for model in MODELS:
        if model in _down and model != MODELS[-1]:
            print(f"{model} 這次執行已失敗過，直接改用下一個模型")
            continue
        for k in range(tries):
            try:
                resp = client().models.generate_content(
                    model=model, contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=schema, temperature=0.2))
                print(f"（使用模型：{model}）")
                return resp
            except (errors.ServerError, errors.ClientError) as e:
                if isinstance(e, errors.ClientError) and e.code != 429:
                    raise
                wait = 20 * (k + 1)
                print(f"{model} 暫時無法使用（{e.code}），{wait} 秒後重試…")
                time.sleep(wait)
        _down.add(model)
        print(f"{model} 重試 {tries} 次仍失敗，改用下一個模型")
    raise RuntimeError("所有模型都失敗")


# ---------- 輸出格式（response_schema） ----------
class NewsScore(BaseModel):
    id: int
    category: Literal["AI", "半導體", "政策", "無關"]
    score: int
    event_id: int
    reason: str


class NewsSummary(BaseModel):
    id: int
    title_zh: str
    summary: str
    why: str
    supported: bool


class StockJudgement(BaseModel):
    id: int
    sentiment: Literal["利多", "利空", "中性", "無關"]
    event_id: int
    summary: str
    reason: str


# ---------- Prompt ----------
PROMPT_SCORE = """你是一位財經科技新聞編輯，要替台灣的股票投資人挑選每日重要的國際新聞。
以下每則新聞格式為「編號. [媒體] 標題」。請對每一則新聞輸出：

- category：AI、半導體、政策（政府法規、出口管制、關稅、地緣政治）或「無關」
- score：重要性 1–5 分
- event_id：同一個事件的新聞請給相同的 event_id，使用該事件中編號最小那則新聞的編號
- reason：用繁體中文一句話說明評分理由

評分規則：
- 高分（4–5）：有具體事實，例如誰做了什麼決定、具體數字、官方政策，且對產業或股市有實際影響
- 低分（1–2）：個股推薦或「受惠股」清單、盤後解釋漲跌的文章、疑問句標題、使用「狂飆」「震驚」「必看」等誇張字眼但缺乏具體事實的標題
- 只能根據標題判斷，不要補充標題沒有的資訊

新聞列表：
{news_list}"""

PROMPT_SUMMARY = """你是財經科技新聞編輯，要替台灣投資人整理晨報。請對每則新聞輸出：

- title_zh：繁體中文標題（英文新聞請翻譯）
- summary：繁體中文摘要
- why：一句話說明為什麼重要、可能影響哪些產業或公司
- supported：內容是否支持標題的說法（標題誇大或內文沒有實質內容則為 false；無原文時填 true）

嚴格規則：
- title_zh、summary、why 三個欄位一律使用繁體中文；英文新聞必須翻譯成繁體中文，不可以保留英文原句
- 只能使用「內容」裡出現的資訊，不可以加入自己的知識或推測
- 有原文的新聞：摘要寫 2–3 句，數字必須和原文一致
- 無原文的新聞：摘要只寫 1 句，只能改寫標題本身，不可以補充任何標題沒有的細節

{blocks}"""

PROMPT_STOCK = """你是股票研究員（台股與美股）。請判斷每則新聞對「目標股票」的影響，輸出：

- sentiment：利多、利空、中性或無關
- event_id：同一支股票的同一個事件請給相同的 event_id，使用該事件中編號最小那則新聞的編號
- summary：繁體中文摘要
- reason：一句話說明判斷原因

判斷規則：
- 利多或利空必須是「新發生、已公布的具體事件」，例如公司公告、營收或財報數字、新訂單、新產能、政府政策、法規、訴訟、重大合作
- 以下一律判為「中性」：
  - 描述股價漲跌、大盤走勢、技術分析、法人或外資買賣超的盤勢文章
  - 法人、分析師的「看好」「預估」「目標價」等意見，即使文中提到預估數字也一樣，因為這是意見而不是事件
  - 個股推薦、概念股、受惠股清單
  - 任何人（包括企業家、名人、官員）對未來的預測、願景或看法，例如「某某預估未來將有數十億台機器人」
  - 人物獲獎、榮譽學位、出席活動或演講等和公司營運沒有直接關係的消息
- 新聞主角不是目標股票、只是順帶提到，判為「無關」
- 一篇盤勢文章若順帶提到一個具體事件，請針對該事件判斷，並在 reason 中說明是哪個事件

摘要規則：
- 只能使用「內容」裡的資訊，不可加入自己的知識或推測
- 有原文：2–3 句，數字必須和原文一致
- 無原文：只寫 1 句，只能改寫標題

{blocks}"""
