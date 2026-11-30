"""均線狀態機（交接報告書 9.2，原樣沿用）與休市判斷用的狀態檔（第 6 節）。"""
import json
from pathlib import Path

STATE_FILE = Path(__file__).resolve().parent.parent / "data" / "state.json"


def next_state(state, distance):
    """依第 3.2 節規則，回傳 (新狀態, 原因)"""
    in_zone = -3 <= distance < 0
    if state == "取消":
        return "已取消", "使用者手動取消"
    if state == "追蹤中":
        if distance < -3:
            return "未追蹤", "跌破 −3%，停止追蹤（當天最後播報一次）"
        if distance >= 0:
            return "追蹤中", "已站上均線，維持追蹤"
        return "追蹤中", "仍在 −3%～0% 區間，維持追蹤"
    if state == "已取消":
        if in_zone:
            return "已取消", "仍在區間內，維持取消（不自動恢復）"
        return "未追蹤", "已離開區間，解除取消"
    if in_zone:
        return "追蹤中", "進入 −3%～0% 區間，開始追蹤"
    return "未追蹤", "不在區間內"


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
