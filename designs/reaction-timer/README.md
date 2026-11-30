# Reaction timer

How fast can you react? Start a round, and the LEDs go dark. After a random wait of 1 to 3.5 seconds
they all light up, and you press button S1 as fast as you can. The FPGA counts its 27 MHz clock from
the moment the LEDs light until the press, so the time is exact to about 37 ns. Your Python code
only reads the result afterwards, so the USB link's delay does not change it. Pressing before the
LEDs light is a foul.

Built with [nanopynq](https://github.com/fabricgate/nanopynq). Nothing to install: in Chrome or Edge,
on this version's page, select your board, press **Open the panel**, then **Write to the board**,
**Connect**, and **Open the notebook**.

## What is on the board

| IP | Address | What it is |
| --- | --- | --- |
| `timer` | `0x7000` | the reaction timer, timing S1 |
| `buttons` | `0x2000` | buttons S1 and S2, as they are now |
| `leds` | `0x1000` | the six on-board LEDs, when no round is running |
| `sys` | `0x0` | design information |

The registers of `timer` (byte offsets):

| Offset | Name | Access | Meaning |
| --- | --- | --- | --- |
| `0x0` | `ctrl` | wo | write `1` to start a round (also restarts a round in progress), `2` to clear `best` |
| `0x4` | `status` | ro | `0` idle, `1` waiting (LEDs dark), `2` go (LEDs lit), `3` done, `4` foul |
| `0x8` | `cycles` | ro | clock cycles from the LEDs lighting to the press, of the last done round |
| `0xc` | `best` | ro | the smallest `cycles` since the design was written or `best` was cleared, `0` for none |

Divide a cycle count by 27,000 for milliseconds. A foul does not change `cycles` or `best`, and
holding S1 down when a round starts is a foul at once. While a round is waiting or going, the timer
drives the LEDs. When it ends, they go back to the `leds` GPIO.

S1 is read without a debounce on purpose. The round ends at the first moment the contact closes, so
its bounce after that cannot count. A debounce would wait 20 ms and add that to every time.

**Tang Nano 9K:** S1 in this README is the button on FPGA pin 3 and S2 the one on pin 4, as the 9K's
schematic names their nets. Current 9K boards print the labels the other way round, so on a 9K, S1
here is the button printed **S2**.

## Try it

Play one round: run the cell, wait for the LEDs to light, and press S1.

```python
import time

def play():
    while ol.buttons[0].read():           # S1 still held from the last round: a start now would be a foul
        time.sleep(0.01)
    time.sleep(0.5)                       # and let its contact settle
    ol.timer.write(0x0, 1)                # start: the LEDs go dark
    while ol.timer.read(0x4) in (1, 2):   # waiting, then go
        time.sleep(0.01)
    if ol.timer.read(0x4) == 4:
        return "foul: too early"
    return f"{ol.timer.read(0x8) / 27_000:.1f} ms"

play()
```

The loop only checks every 10 ms whether the round is over. The time itself is counted in the FPGA.
The round waits for S1 as long as it takes. Press **Stop** to give up.

Best of five:

```python
print([play() for _ in range(5)])
print(f"best: {ol.timer.read(0xC) / 27_000:.1f} ms")
ol.timer.write(0x0, 2)  # clear best for the next player
```

From local Python with `pip install "nanopynq[fabricgate]"`:

```python
from nanopynq import Overlay

ol = Overlay("fabricgate://fabricgate/reaction-timer:1.0.0", board="tangnano9k")  # or board="tangnano20k"
```

## License

MIT License. Copyright (c) 2026 FabricGate Contributors.
