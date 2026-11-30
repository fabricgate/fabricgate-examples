# HDMI test pattern

Sends a 640×480 picture at 60 frames per second out of the board's HDMI connector: eight colour bars
with a one-pixel white border, or a single colour you choose. Use it to check a monitor, a cable or a
capture card, or as the starting point for your own video output. The signal is DVI (video only, no
audio), which every HDMI input accepts.

The FPGA makes everything itself. A PLL turns the 27 MHz crystal into 126 MHz and divides it to the
25.2 MHz pixel clock (640×480@60 nominally uses 25.175 MHz, so this is 0.1 % fast, well within what
monitors accept). Three TMDS encoders turn each pixel into 10-bit words, and the I/O serialisers send
them at 252 Mbit/s per lane. The design also counts the frames it sends, so you can check that the
video clock runs even without a monitor.

Built with [nanopynq](https://github.com/fabricgate/nanopynq). Nothing to install: in Chrome or Edge,
on this version's page, select your board, press **Open the panel**, then **Write to the board**,
**Connect**, and **Open the notebook**.

## What is on the board

| IP | Address | What it is |
| --- | --- | --- |
| `video` | `0x6000` | the test pattern generator on the HDMI connector |
| `leds` | `0x1000` | the six on-board LEDs |
| `buttons` | `0x2000` | buttons S1 and S2 |
| `sys` | `0x0` | design information |

The registers of `video` (byte offsets):

| Offset | Name | Access | Meaning |
| --- | --- | --- | --- |
| `0x0` | `ctrl` | rw | `0`: colour bars (white, yellow, cyan, green, magenta, red, blue, black) with a white border; `1`: the solid `color` |
| `0x4` | `color` | rw | `0xRRGGBB` for the solid mode |
| `0x8` | `frames` | ro | frames sent since the design started: about 60 a second |

A change of `ctrl` or `color` takes effect a few pixels after the write, part-way through the frame
being sent. That frame shows the old setting above and the new one below.

## Try it

With nothing connected, check that the video clock runs. `frames` should go up by about 60 a second:

```python
import time
f0 = ol.video.read(0x8)
time.sleep(1)
ol.video.read(0x8) - f0     # about 60
```

Connect a monitor or a capture card to the HDMI connector. You should see the colour bars. Switch to a
solid colour:

```python
ol.video.write(0x4, 0x2060FF)   # color: a blue
ol.video.write(0x0, 1)          # ctrl: solid
```

Step through a few colours, one second each, then go back to the bars:

```python
import time
for c in (0xFF0000, 0x00FF00, 0x0000FF, 0xFFFFFF, 0x000000):
    ol.video.write(0x4, c)
    time.sleep(1)
ol.video.write(0x0, 0)          # ctrl: colour bars
```

From local Python with `pip install "nanopynq[fabricgate]"`:

```python
from nanopynq import Overlay

ol = Overlay("fabricgate://fabricgate/hdmi-pattern:1.0.0", board="tangnano9k")  # or board="tangnano20k"
```

## License

MIT License. Copyright (c) 2026 FabricGate Contributors.
