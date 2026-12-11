# Mandelbrot

Computes the Mandelbrot set in hardware. You give the FPGA a point c of the complex plane and an
iteration limit. It repeats z = z² + c from z = 0 and counts the steps until |z| grows past 2, which
means the point is outside the set. A point that never escapes within the limit is (probably) inside
it. Draw the counts for a grid of points and the familiar shape appears.

The FPGA does the arithmetic in 32-bit fixed point on three of its DSP multipliers, at one iteration
every two clocks: 13.5 million iterations per second at 27 MHz. Writing a point and reading the
result back over the USB serial link takes much longer than the calculation itself.

Built with [nanopynq](https://github.com/fabricgate/nanopynq). Nothing to install: in Chrome or Edge,
on this version's page, select your board, press **Open the panel**, then **Write to the board**,
**Connect**, and **Open the notebook**.

## What is on the board

| IP | Address | What it is |
| --- | --- | --- |
| `mandelbrot` | `0x7000` | the escape-time iterator |
| `buttons` | `0x2000` | buttons S1 and S2 |
| `leds` | `0x1000` | the six on-board LEDs |
| `sys` | `0x0` | design information |

The registers of `mandelbrot` (byte offsets):

| Offset | Name | Access | Meaning |
| --- | --- | --- | --- |
| `0x0` | `cx` | rw | real part of c, signed Q4.28 |
| `0x4` | `cy` | rw | imaginary part of c, signed Q4.28; **a write starts the calculation** |
| `0x8` | `max_iter` | rw | iteration limit (16 bits) |
| `0xc` | `status` | ro | `1` while busy |
| `0x10` | `iter` | ro | iterations until \|z\|² > 4, or `max_iter` if it never escapes; final once `status` is `0` |

Q4.28 means the register holds the number times 2^28, as a 32-bit two's complement integer: `1.0` is
`0x10000000` and `-0.5` is `0xF8000000`. The range is -8 to 8 with a step of 2^-28 (about 4e-9), so you
can zoom in a long way. Writing `cy` starts with the `cx` and `max_iter` written before it. You can
write the next point's `cx` while a calculation runs, and a `cy` write while busy starts over.

## Try it

Draw the set in text:

```python
def fix(v):
    return round(v * (1 << 28)) & 0xFFFFFFFF

def iterations(x, y):
    ol.mandelbrot.write(0x0, fix(x))
    ol.mandelbrot.write(0x4, fix(y))  # starts the calculation
    while ol.mandelbrot.read(0xC):    # busy
        pass
    return ol.mandelbrot.read(0x10)

ol.mandelbrot.write(0x8, 32)          # max_iter
shades = " .:-=+*#%@"
for row in range(16):
    y = 1.2 - row * 0.16
    print("".join(shades[min(iterations(-2.1 + col * 0.05, y), 31) * len(shades) // 32] for col in range(56)))
```

It takes a while: every point is four round trips over the serial link.

### Check the board against Python

This function computes exactly what the hardware computes, with the same fixed-point rounding: each
product is shifted right by 28 (rounded down), and the escape test uses the full products.

```python
def reference(cx, cy, max_iter):
    """iter for c = (cx + cy*1j) / 2**28, with cx and cy as signed integers."""
    x = y = 0
    for n in range(max_iter):
        xx, yy, xy = x * x, y * y, x * y
        if xx + yy > 4 << 56:
            return n
        x, y = ((xx - yy) >> 28) + cx, (xy >> 27) + cy
    return max_iter

import random
for _ in range(200):
    x, y = random.uniform(-2.2, 0.8), random.uniform(-1.2, 1.2)
    assert iterations(x, y) == reference(round(x * (1 << 28)), round(y * (1 << 28)), 32), (x, y)

ol.mandelbrot.write(0x8, 400)
for cx, cy, want in [(-198055630, 49127880, 242), (-200407173, 29575077, 366), (-195470037, 52377980, 189)]:
    assert iterations(cx / (1 << 28), cy / (1 << 28)) == reference(cx, cy, 400) == want, (cx, cy)
ol.mandelbrot.write(0x8, 32)
print("the board matches the reference")
```

The random points check that the board and the model agree in general. With only 32 iterations,
though, they cannot see the lowest bit. The three fixed points lie close to the edge of the set,
where 400 iterations magnify a difference of one bit. Different rounding, or plain floats, gives
other counts there.

From local Python with `pip install "nanopynq[fabricgate]"`:

```python
from nanopynq import Overlay

ol = Overlay("fabricgate://fabricgate/mandelbrot:1.1.0", board="tangnano9k")  # or board="tangnano20k"
```

## License

MIT License. Copyright (c) 2026 FabricGate Contributors.
