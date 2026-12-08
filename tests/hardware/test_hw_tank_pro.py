"""Real TANK PRO on USB (Linux), reads only. Skipped when none is connected.

``pytest --hardware tests/hardware/test_hw_tank_pro.py``
"""

from __future__ import annotations

import pytest

from openvave.errors import NoDeviceFoundError
from openvave.tank_pro import PRESET_SIZE, TankPro
from openvave.trace import trace_hook
from openvave.transport.usb import find_tank_pro

pytestmark = pytest.mark.hardware


async def test_identity_and_backup_on_hardware() -> None:
    try:
        find_tank_pro()
    except NoDeviceFoundError:
        pytest.skip("no TANK PRO on USB")
    sent: list[int] = []
    with trace_hook(lambda kind, data: sent.append(data[2]) if kind == "tx" else None):
        async with TankPro.connect_usb() as pedal:
            assert (pedal.identity.name, pedal.identity.firmware) == ("TANK PRO", 40)
            backup = await pedal.backup()
    assert [len(p) for p in backup.presets] == [PRESET_SIZE] * 120
    assert set(sent) == {0x11, 0x23}
