"""Google 試算表「自選股」：讀取、驗證、寫回（交接報告書 3.4、9.7）。

登入方式（服務帳戶），二擇一：
- 環境變數 GOOGLE_SERVICE_ACCOUNT_JSON：金鑰 JSON 的完整內容（GitHub Actions 用）
- 環境變數 GOOGLE_SERVICE_ACCOUNT_FILE：金鑰檔路徑（本機用，預設 service_account.json）
試算表 ID 放在環境變數 SHEET_ID。

【擴充】一支股票可以有多條均線：
- 股票代號：台股 2330、美股 AAPL、指數 ^IXIC、加密貨幣 BTC-USD、期貨 GC=F
  （填 2330.TW 也可以，程式會當成 2330）
- 均線天數：19, 58（逗號分隔，40 以內是短期、超過 40 是長期）
- 追蹤狀態：每條均線各自一個狀態，寫成「19:追蹤中, 58:未追蹤」
  只有一條均線時可以只寫「追蹤中」。要手動取消某條均線，就把它改成「19:取消」
- 追蹤開始日：同樣寫成「19:2026-12-10」
"""
import json
import os
import re

import gspread
from gspread.utils import rowcol_to_a1

from .prices import display_name

SHEET_NAME = "自選股"
REQUIRED = ["股票代號", "名稱", "均線天數", "啟用", "追蹤狀態", "追蹤開始日", "備註"]
STATES = {"", "未追蹤", "追蹤中", "取消", "已取消"}
CODE_RE = r"\^?[0-9A-Z][0-9A-Z.=\-]{0,14}"
SHORT_MAX = 40     # 40 日以內算短期均線


def term(n):
    return "短期" if n <= SHORT_MAX else "長期"


def open_sheet():
    info = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if info:
        gc = gspread.service_account_from_dict(json.loads(info))
    else:
        gc = gspread.service_account(
            filename=os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json"))
    return gc.open_by_key(os.environ["SHEET_ID"]).worksheet(SHEET_NAME)


def parse_days(text):
    """「19, 58」→ [19, 58]；留空 → []；格式錯誤 → None"""
    parts = [p.strip() for p in re.split(r"[,，、\s]+", text) if p.strip()]
    if not all(p.isdigit() and int(p) > 0 for p in parts):
        return None
    return sorted(set(int(p) for p in parts))


def parse_per_ma(text, days):
    """「19:追蹤中, 58:未追蹤」→ {19: "追蹤中", 58: "未追蹤"}
    只有一條均線時，也接受不寫天數的「追蹤中」（舊格式）。
    格式錯誤回傳 None。沒寫到的均線視為空白。
    """
    result = {n: "" for n in days}
    text = text.strip()
    if not text:
        return result
    if ":" not in text and "：" not in text:
        if len(days) == 1:
            result[days[0]] = text
            return result
        return None
    for part in re.split(r"[,，、]+", text):
        if not part.strip():
            continue
        m = re.fullmatch(r"\s*(\d+)\s*[:：]\s*(.*?)\s*", part)
        if not m or int(m.group(1)) not in result:
            return None
        result[int(m.group(1))] = m.group(2)
    return result


def format_per_ma(values):
    """{19: "追蹤中", 58: ""} → 「19:追蹤中, 58:」；全部空白就回傳空字串"""
    if not any(values.values()):
        return ""
    return ", ".join(f"{n}:{v}" for n, v in sorted(values.items()))


class Watchlist:
    def __init__(self, ws, write=True):
        self.ws = ws
        self.write = write          # False = 只讀不寫（測試用）
        self.pending = {}           # 待寫回的儲存格，最後用 flush() 一次寫入
        header = ws.row_values(1)
        missing = [h for h in REQUIRED if h not in header]
        if missing:
            raise ValueError(f"試算表缺少欄位：{'、'.join(missing)}")
        self.col = {h: header.index(h) + 1 for h in REQUIRED}

    def update(self, row, field, value):
        """先記下來，flush() 時一次寫回
        （Google 試算表每分鐘寫入次數有限，45 支股票逐格寫會超過限制）"""
        self.pending[rowcol_to_a1(row, self.col[field])] = value

    def flush(self):
        if self.write and self.pending:
            self.ws.batch_update([{"range": a1, "values": [[v]]}
                                  for a1, v in self.pending.items()])
            print(f"  已寫回試算表 {len(self.pending)} 格")
        self.pending = {}

    def read(self):
        """回傳 (股票清單, 錯誤訊息清單)。格式錯誤的列跳過。"""
        records = self.ws.get_all_records(numericise_ignore=["all"])   # 全部當文字讀
        stocks, errors = [], []
        for row, rec in enumerate(records, start=2):
            rec = {k: str(rec.get(k, "")).strip() for k in REQUIRED}
            if not any(rec[k] for k in REQUIRED if k != "備註"):
                continue                                  # 整列空白
            code = rec["股票代號"].upper()
            code = re.sub(r"^(\d{4,6}[A-Z]?)\.TWO?$", r"\1", code)   # 2330.TW → 2330

            def err(msg):
                errors.append(f"第 {row} 列 {code or '（空白）'}：{msg}")

            if not re.fullmatch(CODE_RE, code):
                err("股票代號格式錯誤（0050 這類代號請把欄位設成純文字）")
                continue
            if rec["啟用"] not in ("是", "否"):
                err("「啟用」必須填「是」或「否」")
                continue
            days = parse_days(rec["均線天數"])
            if days is None:
                err("均線天數必須是正整數（多條用逗號分隔，例如 19, 58）或留空")
                continue
            states = parse_per_ma(rec["追蹤狀態"], days)
            if states is None or not set(states.values()) <= STATES:
                err("追蹤狀態格式錯誤，例如「19:追蹤中, 58:未追蹤」，"
                    "狀態只能是 未追蹤／追蹤中／取消／已取消")
                continue
            starts = parse_per_ma(rec["追蹤開始日"], days)
            if starts is None:
                err("追蹤開始日格式錯誤，例如「19:2026-12-10」")
                continue
            name = rec["名稱"]
            if not name:
                name = display_name(code)
                if not name:
                    err("股票代號查不到（剛上市的新股請手動填名稱）")
                    continue
                self.update(row, "名稱", name)            # 自動補上名稱並寫回
            stocks.append({
                "row": row,
                "code": code,
                "name": name,
                "ma_days": days,
                "enabled": rec["啟用"] == "是",
                "states": states,            # {均線天數: 狀態}
                "start_dates": starts,       # {均線天數: 開始追蹤日}
            })
        return stocks, errors
