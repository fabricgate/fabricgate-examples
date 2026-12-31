# fabricgate/blink

The smallest FPGA design there is: a counter that turns an LED on and off once per second. Use it to check that
your board, cable and programming tool work before trying something bigger.

## Supported platforms

| Platform | FPGA | LED | Clock |
| --- | --- | --- | --- |
| `shrike-lite/programmer` | Renesas ForgeFPGA SLG47910V | FPGA user LED (`GPIO16`) | internal 50 MHz oscillator |

The blink logic is plain Verilog with no vendor primitives, so more boards can be added as platforms of this same
design.

## Get the bitstream

```sh
pip install fabricgate
fabricgate pull fabricgate/blink:1.0.0 --platform shrike-lite/programmer
```

The download contains `blink.bin` and its `manifest.yaml`.

## Write it to the board

On the Shrike-Lite, the on-board RP2040 loads the FPGA. With the board's MicroPython firmware (the one that provides
the `shrike` module) on the RP2040:

1. Copy `blink.bin` to the RP2040's file system, for example with Thonny or
   `mpremote cp blink.bin :blink.bin`.
2. Run this in MicroPython:

   ```python
   import shrike

   shrike.flash("blink.bin")
   ```

The FPGA user LED then blinks: half a second on, half a second off. See the
[Shrike documentation](https://vicharak-in.github.io/shrike/) for the firmware and board setup.

## How it works

[`rtl/blink.v`](https://github.com/fabricgate/fabricgate-examples/blob/main/designs/blink/rtl/blink.v) counts clocks
and toggles the LED each time it has counted `HALF_PERIOD` of them.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `HALF_PERIOD` | `25000000` | clocks between toggles: 0.5 s at 50 MHz |
| `COUNTER_WIDTH` | `25` | counter bits; must be able to hold `HALF_PERIOD - 1` |

To blink faster, set a smaller `HALF_PERIOD` in the platform's `top.v` and rebuild.

## Build from source

See
[`platforms/shrike-lite-programmer/BUILD.md`](https://github.com/fabricgate/fabricgate-examples/blob/main/designs/blink/platforms/shrike-lite-programmer/BUILD.md).

## License

MIT License. Copyright (c) 2026 FabricGate Contributors.
