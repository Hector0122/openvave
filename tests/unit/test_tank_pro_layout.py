"""Byte map of a TANK PRO preset, as confirmed by moving controls on fw 40 (tank-pro.md)."""

from openvave.tank_pro import PRESET_SIZE, blocks


def test_blocks_reads_switch_and_model_per_panel_position() -> None:
    data = bytearray(PRESET_SIZE)
    data[44] = 1  # WAH on
    data[48] = 1  # AMP on
    data[53] = 1  # REV on
    data[58] = 3  # AMP model 3 (CT-RAND666-DS)
    got = blocks(bytes(data))
    assert [b["block"] for b in got] == [
        "WAH",
        "FX1",
        "FX2",
        "DS",
        "AMP",
        "CAB",
        "EQ",
        "MOD",
        "DLY",
        "REV",
    ]
    assert [b["block"] for b in got if b["on"]] == ["WAH", "AMP", "REV"]
    assert got[4]["model"] == 3
    assert all(b["model"] == 0 for i, b in enumerate(got) if i != 4)
