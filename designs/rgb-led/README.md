# RGB LED

Drives the board's on-board WS2812 RGB LED: one solid colour, a rainbow that cycles through the hues,
or a colour that breathes in and out, with a global brightness. A WS2812 has no clock line. It reads
each bit from the length of a pulse on a single wire (about 0.33 µs for a 0 and 0.8 µs for a 1), which
is easy for an FPGA counting its 27 MHz clock and awkward for software. The circuit sends the colour
about 3,000 times a second, so a new setting shows at once. The animations run in the FPGA, so the
host only writes a register to change them.

Built with [nanopynq](https://github.com/fabricgate/nanopynq). Nothing to install: in Chrome or Edge,
on this version's page, select your board, press **Open the panel**, then **Write to the board**,
**Connect**, and **Open the notebook**.

## What is on the board

| IP | Address | What it is |
| --- | --- | --- |
| `rgb` | `0x7000` | the WS2812 controller, driving the on-board RGB LED |
| `leds` | `0x1000` | the six on-board LEDs |
| `buttons` | `0x2000` | buttons S1 and S2 |
| `sys` | `0x0` | design information |

The registers of `rgb` (byte offsets):

| Offset | Name | Access | Meaning |
| --- | --- | --- | --- |
| `0x0` | `color` | rw | `0xRRGGBB`: the colour in mode 0, and the colour that breathes in mode 2 |
| `0x4` | `mode` | rw | `0` solid, `1` rainbow, `2` breathing |
| `0x8` | `speed` | rw | animation speed: one cycle takes 65.536 s / `speed` (`0` holds the animation where it is; above 32768 the steps are so large that it aliases) |
| `0xc` | `brightness` | rw | each channel becomes channel × (`brightness` + 1) / 256: `255` as is, `0` off |

After the design is written, `color` is `0` (the LED is off) and `brightness` is `255`. A WS2812 at
full white is very bright to look at directly, so the examples dim it first.

## Try it

A dim orange:

```python
ol.rgb.write(0xC, 32)          # brightness: 1/8
ol.rgb.write(0x0, 0xFF6000)    # color
ol.rgb.write(0x4, 0)           # mode: solid
```

A rainbow, once around every 4 seconds:

```python
ol.rgb.write(0x8, 16)          # speed: 65.536 s / 16 = about 4 s
ol.rgb.write(0x4, 1)           # mode: rainbow
```

Breathing blue, one breath every 2 seconds:

```python
ol.rgb.write(0x0, 0x0040FF)
ol.rgb.write(0x8, 33)          # 65.536 s / 33 = about 2 s
ol.rgb.write(0x4, 2)           # mode: breathing
```

Set the colour from the host, for example to show a value. This fades from blue to red over 5 seconds:

```python
import time
ol.rgb.write(0x4, 0)
for i in range(256):
    ol.rgb.write(0x0, (i << 16) | (255 - i))   # from blue to red
    time.sleep(0.02)
```

From local Python with `pip install "nanopynq[fabricgate]"`:

```python
from nanopynq import Overlay

ol = Overlay("fabricgate://fabricgate/rgb-led:1.0.0", board="tangnano20k")
```

## License

MIT License. Copyright (c) 2026 FabricGate Contributors.
