"""Google 試算表「自選股」：讀取、驗證、寫回（交接報告書 3.4、9.7）。

登入方式（服務帳戶），二擇一：
- 環境變數 GOOGLE_SERVICE_ACCOUNT_JSON：金鑰 JSON 的完整內容（GitHub Actions 用）
- 環境變數 GOOGLE_SERVICE_ACCOUNT_FILE：金鑰檔路徑（本機用，預設 service_account.json）
試算表 ID 放在環境變數 SHEET_ID。
"""
import json
import os
import re

import gspread

from .prices import stock_name

SHEET_NAME = "自選股"
REQUIRED = ["股票代號", "名稱", "均線天數", "啟用", "追蹤狀態", "追蹤開始日", "備註"]
STATES = {"", "未追蹤", "追蹤中", "取消", "已取消"}


def open_sheet():
    info = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if info:
        gc = gspread.service_account_from_dict(json.loads(info))
    else:
        gc = gspread.service_account(
            filename=os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json"))
    return gc.open_by_key(os.environ["SHEET_ID"]).worksheet(SHEET_NAME)


class Watchlist:
    def __init__(self, ws, write=True):
        self.ws = ws
        self.write = write          # False = 只讀不寫（測試用）
        header = ws.row_values(1)
        missing = [h for h in REQUIRED if h not in header]
        if missing:
            raise ValueError(f"試算表缺少欄位：{'、'.join(missing)}")
        self.col = {h: header.index(h) + 1 for h in REQUIRED}

    def update(self, row, field, value):
        if self.write:
            self.ws.update_cell(row, self.col[field], value)

    def read(self):
        """回傳 (股票清單, 錯誤訊息清單)。格式錯誤的列跳過。"""
        records = self.ws.get_all_records(numericise_ignore=["all"])   # 全部當文字讀
        stocks, errors = [], []
        for row, rec in enumerate(records, start=2):
            rec = {k: str(rec.get(k, "")).strip() for k in REQUIRED}
            if not any(rec[k] for k in REQUIRED if k != "備註"):
                continue                                  # 整列空白
            code = rec["股票代號"].upper()

            def err(msg):
                errors.append(f"第 {row} 列 {code or '（空白）'}：{msg}")

            if not re.fullmatch(r"[0-9A-Z]{4,6}", code):
                err("股票代號格式錯誤（0050 這類代號請把欄位設成純文字）")
                continue
            if rec["啟用"] not in ("是", "否"):
                err("「啟用」必須填「是」或「否」")
                continue
            days = rec["均線天數"]
            if days and not (days.isdigit() and int(days) > 0):
                err("均線天數必須是正整數或留空")
                continue
            if rec["追蹤狀態"] not in STATES:
                err("追蹤狀態只能是 未追蹤／追蹤中／取消／已取消 或留空")
                continue
            name = rec["名稱"]
            if not name:
                name = stock_name(code)
                if not name:
                    err("股票代號查不到（剛上市的新股請手動填名稱）")
                    continue
                self.update(row, "名稱", name)            # 自動補上名稱並寫回
            stocks.append({
                "row": row,
                "code": code,
                "name": name,
                "sma_days": int(days) if days else None,
                "enabled": rec["啟用"] == "是",
                "state": rec["追蹤狀態"],
                "start_date": rec["追蹤開始日"],
            })
        return stocks, errors
