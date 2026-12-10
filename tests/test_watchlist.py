"""試算表多均線格式與訊號規則的測試"""
import pandas as pd
import pytest

from morning.sheet import parse_days, parse_per_ma, format_per_ma, term
from morning.signals import scale2


@pytest.mark.parametrize("text, expected", [
    ("19, 58", [19, 58]),
    ("58，19", [19, 58]),        # 全形逗號、順序顛倒
    ("20", [20]),
    ("", []),
    ("19, abc", None),
    ("0", None),
])
def test_parse_days(text, expected):
    assert parse_days(text) == expected


@pytest.mark.parametrize("text, days, expected", [
    ("19:追蹤中, 58:未追蹤", [19, 58], {19: "追蹤中", 58: "未追蹤"}),
    ("58:取消", [19, 58], {19: "", 58: "取消"}),
    ("追蹤中", [20], {20: "追蹤中"}),           # 舊格式：只有一條均線
    ("追蹤中", [19, 58], None),                 # 多條均線不能省略天數
    ("30:追蹤中", [19, 58], None),              # 沒有這條均線
    ("", [19, 58], {19: "", 58: ""}),
])
def test_parse_per_ma(text, days, expected):
    assert parse_per_ma(text, days) == expected


def test_format_round_trip():
    values = {58: "未追蹤", 19: "追蹤中"}
    assert format_per_ma(values) == "19:追蹤中, 58:未追蹤"
    assert parse_per_ma(format_per_ma(values), [19, 58]) == values
    assert format_per_ma({19: "", 58: ""}) == ""


def test_term():
    assert term(40) == "短期" and term(41) == "長期"


def run_scale(closes, volumes=None, n=3):
    idx = pd.date_range("2026-01-01", periods=len(closes))
    c = pd.Series(closes, index=idx, dtype=float)
    v = pd.Series(volumes or [100] * len(closes), index=idx, dtype=float)
    return list(scale2(c, v, n))


def test_breakout_then_confirm():
    # 均線下方 → 突破（先買 50%）→ 隔天續漲，量沒放大 → 75%
    pos = run_scale([10, 10, 10, 9, 11, 12])
    assert pos[-2:] == [0.5, 0.75]


def test_breakout_then_confirm_with_volume():
    # 量能是和「前 10 天平均量」比，所以前面要有 10 天以上的資料
    pos = run_scale([10] * 12 + [9, 11, 12], [100] * 14 + [300])
    assert pos[-1] == 1.0


def test_fake_breakout():
    # 突破後隔天下跌、離均線超過 0.5% → 假突破出場
    pos = run_scale([10, 10, 10, 9, 11, 10.8])
    assert pos[-2:] == [0.5, 0.0]


def test_exit_needs_two_down_days():
    # 持有中跌破均線且下跌 → 先觀察（仍持有），隔天續跌才賣出
    pos = run_scale([10, 10, 10, 9, 11, 12, 13, 11, 10])
    assert pos[-3:] == [0.75, 0.75, 0.0]


def test_same_event_by_key_number():
    from morning.stock_news import same_event
    a = "台玻11月合併營收達56.83億元，年成長57.58%創下歷史新高，盤中爆量擠進成交量前五大。"
    b = "台玻公告11月營收為56.83億元創單月新高，月增2.1%、年增達57.58%，外資轉買帶動股價亮燈漲停。"
    c = "台玻宣布斥資30億元擴建玻纖布產能，預計2027年完工。"
    assert same_event(a, b)
    assert not same_event(a, c)
