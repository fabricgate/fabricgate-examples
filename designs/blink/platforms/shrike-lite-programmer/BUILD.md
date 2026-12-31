# Building `blink.bin` for Shrike-Lite

The Renesas ForgeFPGA toolchain is a GUI, so this platform is built by hand (`build: manual`).

> **Status:** the RTL is covered by a simulation (`tests/sim/test_blink.py`), but these steps and `top.v` have not yet
> been run through the vendor tool or on a board. Before publishing a bitstream, do both, and record the exact
> tool version under [Tool version](#tool-version).

## Requirements

- Renesas Go Configure Software Hub, which includes ForgeFPGA Workshop
- A Vicharak Shrike-Lite, to test the result
- [uv](https://docs.astral.sh/uv/), to package it

## Build the bitstream

1. In Go Configure Software Hub, create a project for the **SLG47910V** and open the **ForgeFPGA Workshop**.
   Keep the project outside this repository.
2. Add both Verilog sources; the top module is `top`:
   - `designs/blink/rtl/blink.v`
   - `designs/blink/platforms/shrike-lite-programmer/top.v`
3. Enable the internal **50 MHz oscillator** (OSC).
4. In the **I/O Planner**, make these assignments. Select the LED pin by its function name, `GPIO16`: the GPIO
   number is not the package pin number.

   | Port | Connect to |
   | --- | --- |
   | `clk` | OSC clock output (50 MHz) |
   | `osc_en` | OSC enable |
   | `led` | `GPIO16` output (push-pull, active-high) |
   | `led_oe` | `GPIO16` output enable |

5. Synthesize, then generate the bitstream (this runs place and route). Check that the log has no errors and no
   unassigned ports.
6. Find the generated `.bin` in the project's output folder. If the tool writes several, use the one meant for
   configuration by an external MCU, since the RP2040 loads the FPGA on this board.

## Test it on the board

Flash the file as described in the [design README](../../README.md#write-it-to-the-board). The FPGA user LED should be
on for half a second and off for half a second.

## Package it

Stage the bitstream with the manifest template in a directory outside the repository. **Never commit a `.bin` to Git.**

```bash
mkdir -p /path/to/artifacts
cp /path/to/generated.bin /path/to/artifacts/blink.bin
cp designs/blink/platforms/shrike-lite-programmer/manifest.yaml /path/to/artifacts/
uv run python scripts/pack.py blink --artifact-dir shrike-lite/programmer=/path/to/artifacts
```

`pack.py` fills in the SHA-256 of `blink.bin`, writes the package to `dist/blink/` and validates it.

## Tool version

| Design version | Go Configure Software Hub |
| --- | --- |
| 1.0.0 | not built yet |
