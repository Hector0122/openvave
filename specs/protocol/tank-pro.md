# TANK PRO (read-only)

Reads of one TANK PRO, firmware 40, over USB on Linux, 2026-12-08. Evidence:
`captures/tankpro-fw40/20261208-usb-reads.jsonl`; layout statistics come from a private backup of
all 120 presets. **No write message is documented or supported for this model.** The Tank-G byte
map and write messages ([command-layer.md](command-layer.md)) must not be applied to it.

## USB transport (confirmed)

USB id `3654:7756`, a class-compliant USB-MIDI port. One `00 59` frame of the Tank-G command layer
travels as one SysEx message: `F0`, the **whole frame** repacked into 7-bit bytes, `F7`. The frame
is read as a bit stream, least significant bit of the first byte first, and cut every 7 bits; `n`
bytes become `ceil(8n/7)`, the spare high bits are 0. So `00 32` after `F0` is not a manufacturer
id but the packed `00 59` marker, and the two bytes before `F7` end the frame's normal checksum.

| | Frame | SysEx |
|---|---|---|
| query | `00 59 11 00 00 00 ff` | `F0 00 32 45 00 00 00 40 7F F7` |
| read global | `00 59 23 08 00 00 04 00 00 00 20 04 00 00 d7` | `F0 00 32 0D 41 00 00 00 02 00 00 00 00 42 00 00 00 57 01 F7` |

## Differences from the Tank-G

| | Tank-G fw 96 | TANK PRO fw 40 | Confidence |
|---|---|---|---|
| Handshake `0x11` | `TANK-Gv2_096` | `TANK PRO_040` (same 27-byte payload) | confirmed |
| Stored presets | 36 | 120 | confirmed |
| Preset size | 21 bytes | 388 bytes | confirmed |
| Stored area (type 4, address 0) | header `a5 5a`, preset `i` at `2 + 21·i`, 758 bytes | no header, preset `i` at `388·i`, 46560 bytes; index 120 is refused | confirmed |
| Current preset | type 4 @ `0x10000000` × 21 | same address × 388, same layout as a stored preset | confirmed |
| Global, type 4 @ `0x20000000` × 4 | browsed bank, bank, slot, mode | `04 04 32 00` with the preset at index 4 loaded; meaning unknown | confirmed (read) |
| Device info, type 5 @ `0xD0000000` × 32 | 32 bytes | refused: `00 59 00 01 00 00 01 fe` | confirmed |
| Status, type 4 @ `0xD0000000` × 1 | loopback | refused, same reply | confirmed |

## Preset layout (388 bytes)

Only the name is known. No offset is known to hold the same parameter as on the Tank-G. The
other rows describe patterns over the 120 presets of one pedal; none was tested by moving a control.

| Offset | Pattern | Meaning | Confidence |
|---|---|---|---|
| 0–19 | ASCII padded with NUL (longest seen: 15) | preset name | observed |
| 20–21 | 56, 60, 64 or 66 (u16 LE) | unknown | — |
| 22–23 | always 80 (u16 LE) | unknown | — |
| 24–33 | always 0 | unknown | — |
| 34–43 | always `00 01 … 09` | unknown; perhaps the order of 10 blocks | hypothesis |
| 44–53 | 10 bytes, each 0 or 1 | unknown; perhaps the 10 block switches | hypothesis |
| 54–63 | 10 small numbers | unknown; perhaps the model of each block | hypothesis |
| 64–303 | 10 groups of 12 little-endian 16-bit values, some negative | unknown; perhaps the parameters of each block | hypothesis |
| 304–363 | mostly constant; 321, 324 and 327 always repeat byte 58 | unknown | — |
| 364–367 | always ASCII `NGD4` | unknown | — |
| 368–387 | always 0 | unknown | — |
