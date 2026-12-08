# TANK PRO (read-only)

Reads of one TANK PRO, firmware 40, over USB on Linux, 2026-12-08. Evidence:
`captures/tankpro-fw40/20261208-usb-reads.jsonl`; layout statistics come from a private backup of
all 120 presets. openvave's only writes to this model change one control of the current preset (volume, block
switches, models, block values), load a stored preset,
or save the current preset into a slot (`openvave.protocol.tank_pro_writes`); see "Edit-buffer
write", "Preset select" and "Save". The Tank-G byte map and write messages ([command-layer.md](command-layer.md)) must not be
applied to it.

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
| Global, type 4 @ `0x20000000` × 4 | browsed bank, bank, slot, mode | bytes 0 and 1: index of the current preset (`04 04` at index 4, `77 77` at index 119; which one is "browsed" is unknown); byte 2: MUSIC level (50→70 read `32`→`46`); byte 3: unknown | confirmed |
| Device info, type 5 @ `0xD0000000` × 32 | 32 bytes | refused: `00 59 00 01 00 00 01 fe` | confirmed |
| Status, type 4 @ `0xD0000000` × 1 | loopback | refused, same reply | confirmed |

## Preset layout (388 bytes)

Rows marked **confirmed** were checked by moving one control on the pedal and reading the current
preset (type 4 @ `0x10000000`) before and after; only the expected bytes changed. Test preset:
`USER PRESET 120` (slot 30D), never saved. The other rows describe patterns over the 120 presets of
one pedal. No offset holds the same parameter as on the Tank-G.

Block order (position `i` = 0…9), as on the panel buttons: WAH, FX1, FX2, DS, AMP, CAB, EQ, MOD,
DLY, REV.

| Offset | Pattern | Meaning | Confidence |
|---|---|---|---|
| 0–19 | ASCII padded with NUL (longest seen: 15) | preset name | observed |
| 20–21 | u16 LE | preset volume (VOL on the home screen) | confirmed: 60→23 |
| 22–23 | u16 LE | preset tempo (BPM); the MOD and DLY S-Bpm values (240, 264) follow it | confirmed: 80→120 in TAP, all three moved; leaving with HOME reverted all three to 80 |
| 24–33 | always 0 | unknown | — |
| 34 + p | u8 block index | block at chain position `p`; switches, models and values stay keyed by block, not position | confirmed: swapping WAH/FX1 gave `01 00 02 …`, swapping back `00 01 …`, swapping DLY/REV `… 09 08` |
| 44 + i | u8, 0 off / 1 on | switch of block `i` | confirmed: WAH → 44, DS → 47, AMP → 48, DLY → 52, REV → 53, each 0→1, no other byte moved |
| 54 + i | u8 model number | model of block `i` | confirmed: AMP (58) 0→1→3 stepping the model list; DS (57) 0→6; MOD (61) 0→2 = Flanger |
| 64 + 24·i + 2·k | i16 LE, value as on screen | value `k` (0–11) of block `i`; kept when the model changes | confirmed on AMP (below) |
| 304–362 | mostly constant; in stored presets 321, 324 and 327 repeat byte 58 | unknown; 321 did not follow live AMP model changes | — |
| 363 | u8 | probably the chain editor's cursor: 1 after swapping positions 0/1, 0 after swapping back, 8 after swapping positions 8/9; 0 in all 120 stored presets | observed |
| 364–367 | always ASCII `NGD4` | unknown | — |
| 368–387 | always 0 | unknown | — |

### Block values

| Block | Offset | k | Parameter | Range | How confirmed |
|---|---|---|---|---|---|
| WAH | 64 | 0 | Value (pedal position) | 0–100? | 50→75 |
| WAH | 66 | 1 | Gain | 0–100? | screen order only |
| WAH | 68 | 2 | Level | 0–100? | 50→64 |
| DS | 136 + 2·k | 0–7 | same 8 as AMP: Gain, Level, Bass, Middle, Treble, Reso, Pres, Bright | 0–100? | Middle (142) 50→80, Pres (148) 50→70; names from screen |
| AMP | 160 | 0 | Gain | 0–100? | 50→70 on screen, only 160 moved |
| AMP | 162 | 1 | Level | 0–100? | 50→80 |
| AMP | 164 | 2 | Bass | 0–100? | screen order only |
| AMP | 166 | 3 | Middle | 0–100? | 50→30 |
| AMP | 168 | 4 | Treble | 0–100? | screen order only |
| AMP | 170 | 5 | Reso | 0–100? | 0→40 |
| AMP | 172 | 6 | Pres (page 2) | 0–100? | 50→70 |
| AMP | 174 | 7 | Bright (page 2) | 0–100? | 100→60 |
| CAB | 184 | 0 | Level | 0–100? | 80→40 |
| CAB | 186 | 1 | Lcut, Hz | ? | 20→50 |
| CAB | 188 | 2 | Hcut, hundreds of Hz | ? | 18.0k→10.5k read 180→105 |
| EQ | 208 + 2·k | 0–5 | 100Hz, 200Hz, 400Hz, 800Hz, 1.6kHz, 3.2kHz; **half-dB steps** (screen = value / 2) | −24…24 (±12 dB) | 100Hz +3→6, 400Hz −3→−6, 3.2kHz max +12→24 |
| MOD | 232 | 0 | Speed: tenths (screen = value / 10) with Sync off; a note value with Sync on (6 = 1/4) | ? | 1.0 read 10, 2.0 read 20; Sync on turned it to 6 (screen 1/4), Sync off restored the speed |
| MOD | 234 | 1 | Depth | 0–100? | screen order only |
| MOD | 236 | 2 | Mix | 0–100? | screen order only |
| MOD | 238 | 3 | Sync, 0 off / 1 on | 0–1 | off→on→off |
| MOD | 240 | 4 | S-Bpm | ? | screen order only |
| DLY | 256 | 0 | Time, ms (screen shows seconds) | ? | 0.500 s→0.350 s read 500→350 |
| DLY | 258 | 1 | Fb | 0–100? | screen order only |
| DLY | 260 | 2 | Mix | 0–100? | 50→70 |
| DLY | 262 | 3 | Sync | ? | screen order only |
| DLY | 264 | 4 | S-Bpm | ? | screen order only |
| REV | 280 | 0 | Decay | 0–100? | 20→40 |
| REV | 282 | 1 | Mix | 0–100? | screen order only |
| REV | 284 | 2 | Hpass | 0–100? | screen order only |
| REV | 286 | 3 | LPass | 0–100? | 80→60 |
| REV | 288 | 4 | Depth | 0–100? | screen order only |

### Model numbers

The model byte is the number in the printed manual ("Effects Description") **minus 1**. The DS,
AMP and CAB lists are transcribed in `src/openvave/tank_pro_models.py`. WAH (14), FX1/FX2 (20 each,
same list), EQ (8), MOD (20), DLY (27) and REV (18) come from the per-module pages of the official
manual PDF (`manualf.oss-cn-hongkong.aliyuncs.com/manual/Combined-Effect-Pedals/TANK-PRO.pdf`), in
the order those pages list them, with each effect's parameters. That order is checked for model 0
of each block and for MOD model 2 = Flanger (the manual's summary table, which lists MOD in a
different order, is wrong for the pedal). Changing a MOD model resets the values to that model's
defaults (Flanger: Speed 10, Depth 50, Fb 50, Mix 50, Sync 0, S-Bpm 80, all six matching the
screen); changing an AMP or DS model keeps them. The manual's
parameter lists can be short: it gives X-Wah only "Value" and Noise Gate++ only "Gate", while the
screen shows Value/Gain/Level and Gate/Detect. Checked on the pedal:

| Block | Number | Name on screen |
|---|---|---|
| AMP | 0 | CT-RJ20-CL |
| AMP | 1 | CT-JIMI1-OD |
| AMP | 3 | CT-RAND666-DS |
| WAH | 0 | X-Wha |
| DS | 6 | CT-BOSS-OD |
| CAB | 0 | RonaldJC120-C |
| EQ | 0 | Guitar EQ 6 |
| MOD | 0 | Chorus |
| DLY | 0 | Clean |

### FX1 / FX2

Each FX model gives the 12 values its own meaning, so no names are fixed for these blocks.
Seen on FX1 model 0 (Noise Gate ++): value 0 = Gate (88, 50→66), value 1 = Detect (90, a list:
0 Input, 1 PreGate). Rule observed on every block so far: values are stored in screen order, page
by page, so a model's names only need its screen list.

## Edit-buffer write (observed, 2026-12-08)

One write was sent by hand (a scratch script, not openvave), with the owner's approval, twice: the
Tank-G `0x22` frame to type 4 @ `0x10000000 + 44` (WAH switch of the current preset), one byte `00`:

| | Frame | SysEx |
|---|---|---|
| write | `00 59 22 09 00 00 04 2c 00 00 10 01 00 00 00 be` | — |
| reply | `00 59 00 01 00 00 00 ff` (the Tank-G ACK) | `F0 00 32 01 08 00 00 00 00 7F 01 F7` |

Reading the current preset back gave byte 44 = 0 with no other byte changed, and the WAH button
light went off on the pedal (owner).

A two-byte write of one value also worked: `00 59 22 0a 00 00 04 a0 00 00 10 02 00 00 1e 00 2b`
(AMP Gain, offset 160, 70 → 30) got the same ACK, read back as `1e 00` with no other byte changed,
and the pedal's screen showed the new Gain by itself (owner). The preset was not saved. Writes to
the stored area (addresses below `0x10000000`) and saving are untested.

A model write was accepted too: `00 59 22 09 00 00 04 3f 00 00 10 01 00 00 01 aa` (REV model,
offset 63, Room → Hall). The pedal itself reset the REV values to Hall's defaults (Decay 40→20,
LPass 60→80), as when the model is changed by hand, and the screen showed Hall (owner). An AMP
model chosen from `openvave ui` also changed on the pedal (owner).

## Preset select (observed, 2026-12-08)

The Tank-G preset select works with the TANK PRO's 120 indexes: type 4 @ `0xE0000000 + i`, one
byte `01`. `00 59 22 09 00 00 04 76 00 00 e0 01 00 00 01 a3` (i = 118) got the ACK; global bytes 0
and 1 went `77 77` → `76 76` and the current preset became `USER PRESET 119` (30C).

## Save (observed, 2026-12-08)

The Tank-G save sequence works: write the whole stored preset (type 4 @ `388·i` × 388), then the
commit (type 4 @ `0xF0000000`, no data, frame `00 59 22 08 00 00 04 00 00 00 f0 00 00 00 0b`).
Both got the ACK. Test on slot 30D (i = 119) after a full backup: the same bytes with the name
`OPENVAVE TEST`; reading all 120 presets showed only bytes 0–14 of 30D changed; after a power
cycle (about 10 s off) the pedal showed `OPENVAVE TEST` in 30D (owner); writing the original name
back left all 120 presets byte-identical to the backup. Right after the slot write, before the
commit, a read of the slot already returned the new bytes.

## IR load into a CAB model (observed, 2026-12-08)

Captured from M-EFCS on Android over Bluetooth (btsnoop log; the BLE link carries the same
`00 59` frames as USB, written to the vendor characteristic, replies as notifications):
`captures/tankpro-fw40/20261208-ble-ir-upload.json`. The IR was a synthetic 44.1 kHz / 24-bit /
mono file of 1024 samples, stored as CAB #58 (model 57); the pedal then listed it by its name.
All writes are type **5** and each got the ACK. openvave sent the same sequence over **USB** the
same day (file `openvave-prueba-ir.wav`, name `desde la PC`): the pedal showed CAB #58 as
"desde la PC", so the frames work over USB as well.

1. **File buffer**, type 5 at `0` × 6164 bytes, in chunks of 1015 (`0`, `0x3F7`, `0x7EE`, … the
   last one 74 bytes):
   - bytes 0–3 `CAB\0`; 4–17 name, ASCII padded with NUL (13 characters at most, M-EFCS cuts
     longer names); 18–19 `01 32` (meaning unknown, sent unchanged);
   - bytes 20–6163: 2048 samples, signed 24-bit little-endian, **exactly the file's samples**
     (no conversion, no normalisation); a shorter file is padded with zeros. M-EFCS only takes
     44.1 kHz files; openvave converts other rates itself (windowed sinc, level kept).
   M-EFCS sends this first with an empty name.
2. **Audition**: type 5 at `0xA0000000`, one byte `02`.
3. **Name**: the 20-byte header again (type 5 at `0`) with the name.
4. **Store**: type 5 at `0xF0000000 + 0x100 + model`, one byte `00` (`0xF0000139` for model 57,
   `0xF0000138` for model 56 in a second upload: the numbering holds).
   Only model 57 is confirmed; openvave refuses the others until a second one is checked.

## NAM load into an AMP model (observed, 2026-12-08)

Captured from M-EFCS on Android over BLE: `captures/tankpro-fw40/20261208-ble-nam-direct.json`.
M-EFCS has two NAM paths (read in its code with blutter, Dart 3.11.4):

- **"A2 Full (NAN)" / optimized**: the `.nam` file's sha256 goes to `community.m-vave.com/bbs/api`
  (`namhash`, `uploadnam`), and M-VAVE's server sends back data its own server trained (`AM5`
  header, other EQ values). That data cannot be worked out from the file, so openvave does not use
  this path.
- **"A2 Lite (Original)" / direct**: a local conversion (`nam_a2_lite_exporter.dart`). This is
  the one openvave reproduces (`openvave.tank_pro_nam`). M-EFCS only offers it from the Import tab
  ("Load AMX/NAM File to List", then Audition), for an AMP and an A2 file.

The file must be a NAM A2 `SlimmableContainer` whose first (small) submodel is the 3-channel
WaveNet M-EFCS expects:
- 23 layers, kernels `6×14, 15, 15, 6×7`;
- dilations `1 3 7 17 41 101 239` twice, then `1 13`, then `1 3 7 17 41 101 239`;
- head kernel 16;
- 1871 weights.

A1 files are refused, as M-EFCS does. Buffer, 7836 bytes, little-endian float32 after the header:

| Bytes | Content |
|---|---|
| 0–23 | `NAM\0`, name (13 ASCII + NUL), `64 64 3c 1e 00 00` |
| 24–59 | 9 fixed EQ values `150 -20 20 425 -15 15 1800 -10 10` |
| 60–7543 | the 1871 weights; every matrix `[out][in][k]` becomes `[k][in][out]`, vectors unchanged |
| 7544–7547 | `BEND` |
| 7548–7835 | warm-up state with silence at the input: the 3 channels entering each of the 23 layers, then the sum of the 23 layers' activations (LeakyReLU 0.01) |

openvave's buffer is byte-identical to M-EFCS's up to `BEND`. In the state, values differ from
the 5th significant digit at most (M-EFCS adds in another order).

Frames, all type 5, each ACKed:
1. the buffer at `0` in chunks of 1015 (the last one 731 bytes);
2. audition, `0xA0000000` = `01`;
3. the buffer again;
4. store, `0xF0000000 + model` = `00` (`0xF0000058` for AMP #89).

The pedal then lists the AMP by the buffer's name.

## Name lists (observed, 2026-12-08)

When it connects, M-EFCS reads these (all answered; data seen after the two IR uploads):

| Type | Address | Size | Content |
|---|---|---|---|
| 5 | `0x80000000` | 90 × 14 | CAB model names, NUL-padded, cut to 13 characters (`RonaldJC120_C`); a CAB loaded with an IR shows the IR's name |
| 5 | `0x90000000` | 90 × 14 | AMP model names (`CT-RJ20-CL`, …) |
| 5 | `0xA0000000` | 30 × 14 | DS model names (`CT-D805F-OD`, …) |
| 4 | `0x70200000` | 120 × 17 | stored preset names, NUL-padded (2040 bytes; read in 1015-byte parts) |
| 4 | `0x70600000` | 10 | `AM4\0AM4\0\0{` (unknown) |
| 5 | `0xD0000000` | 32 | device info |

It then polls the global block and `0x70600000` once a second.

## Chain order write (observed, 2026-12-08; used by `openvave ui`)

M-EFCS reorders the chain with one edit-buffer write of the 10 order bytes: type 4 at
`0x10000022` (offset 34) × 10, e.g. `00 01 03 04 05 06 07 02 08 09`, then
`00 01 04 05 06 07 02 03 08 09` in a second move (BLE capture of the NAM session); each got the ACK.
openvave allows any order that lists the 10 block indices once.
