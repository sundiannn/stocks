"""狀態機測試：重現可行性驗證的 13 個案例（含邊界值）。執行：python -m pytest tests"""
import pytest

from morning.state import next_state

CASES = [
    ("", -1.5, "追蹤中"),        # 空白、進入區間
    ("", -3.0, "追蹤中"),        # 邊界：−3% 算在區間內
    ("", 0.0, "未追蹤"),         # 邊界：0% 不在區間內
    ("", -3.01, "未追蹤"),
    ("未追蹤", -0.5, "追蹤中"),
    ("未追蹤", 2.0, "未追蹤"),
    ("追蹤中", -3.01, "未追蹤"),   # 跌破 −3%
    ("追蹤中", -3.0, "追蹤中"),
    ("追蹤中", 1.2, "追蹤中"),     # 站上均線仍維持
    ("取消", -1.0, "已取消"),
    ("已取消", -1.0, "已取消"),    # 仍在區間，不自動恢復
    ("已取消", 0.5, "未追蹤"),     # 站上均線，解除取消
    ("已取消", -4.0, "未追蹤"),    # 跌出區間，解除取消
]


@pytest.mark.parametrize("state,distance,expected", CASES)
def test_next_state(state, distance, expected):
    assert next_state(state, distance)[0] == expected
