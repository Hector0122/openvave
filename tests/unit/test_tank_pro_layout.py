"""Byte map of a TANK PRO preset, as confirmed by moving controls on fw 40 (tank-pro.md)."""

from openvave.tank_pro import PRESET_SIZE, block_values, blocks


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


def test_amp_params_are_named_in_screen_order() -> None:
    data = bytearray(PRESET_SIZE)
    for k, value in enumerate((70, 80, 50, 30, 50, 40, 70, 60)):
        data[160 + 2 * k : 162 + 2 * k] = value.to_bytes(2, "little")
    data[64:66] = (-5).to_bytes(2, "little", signed=True)  # WAH value 0: signed
    got = blocks(bytes(data))
    assert got[4]["params"] == {
        "Gain": 70, "Level": 80, "Bass": 50, "Middle": 30,
        "Treble": 50, "Reso": 40, "Pres": 70, "Bright": 60,
    }  # fmt: skip
    assert block_values(bytes(data), 0)[0] == -5
    assert got[0]["params"] == {}  # WAH not mapped yet
