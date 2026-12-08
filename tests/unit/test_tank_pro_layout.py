"""Byte map of a TANK PRO preset, as confirmed by moving controls on fw 40 (tank-pro.md)."""

from openvave.tank_pro import PRESET_SIZE, block_values, blocks, chain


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
    assert got[0]["params"] == {"Value": -5, "Gain": 0, "Level": 0}


def test_dly_and_rev_params() -> None:
    data = bytearray(PRESET_SIZE)
    for start, values in ((256, (350, 30, 70, 0, 80)), (280, (40, 30, 80, 60, 40))):
        for k, value in enumerate(values):
            data[start + 2 * k : start + 2 * k + 2] = value.to_bytes(2, "little")
    got = blocks(bytes(data))
    assert got[8]["params"] == {"Time": 350, "Fb": 30, "Mix": 70, "Sync": 0, "S-Bpm": 80}
    assert got[9]["params"] == {"Decay": 40, "Mix": 30, "HPass": 80, "LPass": 60, "Depth": 40}


def test_ds_shares_amp_names_and_eq_keeps_half_db_raw() -> None:
    data = bytearray(PRESET_SIZE)
    data[142:144] = (80).to_bytes(2, "little")  # DS Middle
    data[208:210] = (6).to_bytes(2, "little")  # EQ 100Hz +3 dB
    data[212:214] = (-6).to_bytes(2, "little", signed=True)  # EQ 400Hz -3 dB
    data[218:220] = (24).to_bytes(2, "little")  # EQ 3.2kHz +12 dB
    got = blocks(bytes(data))
    assert got[3]["params"]["Middle"] == 80
    assert got[6]["params"] == {
        "100Hz": 6, "200Hz": 0, "400Hz": -6, "800Hz": 0, "1.6kHz": 0, "3.2kHz": 24,
    }  # fmt: skip


def test_mod_params() -> None:
    data = bytearray(PRESET_SIZE)
    for k, value in enumerate((20, 50, 50, 1, 80)):
        data[232 + 2 * k : 234 + 2 * k] = value.to_bytes(2, "little")
    assert blocks(bytes(data))[7]["params"] == {
        "Speed": 20, "Depth": 50, "Mix": 50, "Sync": 1, "S-Bpm": 80,
    }  # fmt: skip


def test_cab_params() -> None:
    data = bytearray(PRESET_SIZE)
    for k, value in enumerate((40, 50, 105)):
        data[184 + 2 * k : 186 + 2 * k] = value.to_bytes(2, "little")
    assert blocks(bytes(data))[5]["params"] == {"Level": 40, "Lcut": 50, "Hcut": 105}


def test_model_names_follow_the_manual_numbering_minus_one() -> None:
    data = bytearray(PRESET_SIZE)
    data[57] = 6  # DS: 7th in the manual
    data[58] = 3  # AMP: No. 4 in the manual
    data[59] = 200  # CAB: beyond the list
    got = blocks(bytes(data))
    assert got[3]["model_name"] == "CT-BOSS-OD"
    assert got[4]["model_name"] == "CT-RAND666-DS"
    assert got[5]["model_name"] is None
    assert got[0]["model_name"] == "X-Wah"


def test_chain_order() -> None:
    data = bytearray(PRESET_SIZE)
    data[34:44] = bytes([0, 1, 2, 3, 4, 5, 6, 7, 9, 8])  # DLY and REV swapped
    assert chain(bytes(data))[-2:] == ["REV", "DLY"]


def test_fx_names_depend_on_the_model() -> None:
    data = bytearray(PRESET_SIZE)
    data[88:90] = (66).to_bytes(2, "little")  # FX1 value 0
    data[90:92] = (1).to_bytes(2, "little")  # FX1 value 1
    got = blocks(bytes(data))
    assert got[1]["model_name"] == "Noise Gate++"
    assert got[1]["params"] == {"Gate": 66, "Detect": 1}
    data[55] = 6  # FX1 model 6 (manual order): Compress Pro
    got = blocks(bytes(data))
    assert got[1]["model_name"] == "Compress Pro"
    assert list(got[1]["params"])[:2] == ["Ratio", "Gain"]
    data[55] = 99  # beyond the list
    assert blocks(bytes(data))[1]["params"] == {}
