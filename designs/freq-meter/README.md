# Frequency meter

Turns the board into a small bench instrument: a frequency counter with two channels and a PWM signal
generator to test it with. The counter counts rising edges during a 100 ms gate timed by the board's
27 MHz clock, so frequency = count × 10 Hz, to within ±10 Hz.

- Channel 0 measures the board's own PWM output, which also drives LED 5. It works with nothing
  connected.
- Channel 1 measures the `ext` pin, for clocks and signals from outside the board.

Built with [nanopynq](https://github.com/fabricgate/nanopynq). Nothing to install: in Chrome or Edge,
on this version's page, select your board, press **Open the panel**, then **Write to the board**,
**Connect**, and **Open the notebook**.

## What is on the board

| IP | Address | What it is |
| --- | --- | --- |
| `pwm` | `0x7000` | the PWM signal generator, driving LED 5 and channel 0 |
| `meter` | `0x5000` | the two-channel frequency counter |
| `leds` | `0x1000` | LEDs 0–4 |
| `buttons` | `0x2000` | buttons S1 and S2 |
| `sys` | `0x0` | design information |

The registers of `pwm` (byte offsets):

| Offset | Name | Access | Meaning |
| --- | --- | --- | --- |
| `0x0` | `ctrl` | rw | bit 0: run. Writing 0 stops the output (low) |
| `0x4` | `period` | rw | 27 MHz clocks per period: the output frequency is 27,000,000 / `period` Hz |
| `0x8` | `duty` | rw | clocks per period the output is high. It needs `0 < duty < period` to toggle |
| `0xc` | `count` | ro | position in the current period |
| `0x10` | `wraps` | ro | periods completed since `ctrl` was set to 1 |

The registers of `meter`:

| Offset | Name | Access | Meaning |
| --- | --- | --- | --- |
| `0x0` | `status` | ro | bit 8: channel 0 has a count, bit 9: channel 1 has a count (bit 0 is always 1) |
| `0x4` | `count0` | ro | rising edges of the PWM output in the last 100 ms (±1) |
| `0x8` | `count1` | ro | rising edges on `ext` in the last 100 ms (±1) |

A count is replaced every 100 ms, but only while its input toggles. The edges of the input itself
carry the count across, so when a signal stops, its count keeps the last value. A bit in `status` is
set from the second gate a channel sees. A channel needs several edges in every gate, so very slow
signals (below a few tens of Hz) are not counted reliably. At such rates the ±10 Hz step is coarse
anyway.
The counts are 24 bits, so the counter wraps at 167 MHz. The pin itself gives out well before that.

## Try it

Make a 1 kHz signal with a 50 % duty cycle and measure it on channel 0. Wait about 300 ms
before the first reading: the counter needs a whole gate on the new signal.

```python
import time

ol.pwm.write(0x4, 27000)   # period: 27 MHz / 27000 = 1 kHz
ol.pwm.write(0x8, 13500)   # duty: 50 %
ol.pwm.write(0x0, 1)       # run
time.sleep(0.3)
print(ol.meter.read(0x4) * 10, "Hz")   # count0 per 100 ms -> Hz
```

Sweep the generator and compare what was set with what was measured:

```python
import time

ol.pwm.write(0x0, 1)       # run
for period in (27_000_000 // f for f in (100, 1_000, 10_000, 100_000, 1_000_000, 6_750_000)):
    ol.pwm.write(0x4, period)
    ol.pwm.write(0x8, period // 2)
    time.sleep(0.3)
    print(f"set {27_000_000 / period:>12.1f} Hz   measured {ol.meter.read(0x4) * 10:>10} Hz")
```

The measured value is a whole number of edges per 100 ms, so it moves in steps of 10 Hz. When
27,000,000 / `period` is not a whole multiple of 10, the count switches between the two neighbours.
For a finer value, average several readings taken 100 ms apart.

### Measuring an outside signal

Connect the signal to the `ext` pin and its ground to the board's GND. The pin is a 3.3 V input, so
do not apply more than 3.3 V. It has a pull-down, so an open pin reads 0 Hz. Then read channel 1:

```python
ol.meter.read(0x8) * 10    # Hz on ext
```

| Board | `ext` pin |
| --- | --- |
| Tang Nano 9K | pin 29 |
| Tang Nano 20K | pin 73 |

The numbers are the FPGA pin numbers that Sipeed's pinout diagrams print next to the header pins.

From local Python with `pip install "nanopynq[fabricgate]"`:

```python
from nanopynq import Overlay

ol = Overlay("fabricgate://fabricgate/freq-meter:1.0.0", board="tangnano9k")  # or board="tangnano20k"
```

## License

MIT License. Copyright (c) 2026 FabricGate Contributors.
