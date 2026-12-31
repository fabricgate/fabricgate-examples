# fabricgate-examples

Official multi-platform FPGA example designs published under the `fabricgate` namespace on [FabricGate](https://fabricgate.dev).

Each design uses a **board-agnostic name** (such as `fabricgate/pwm` or `fabricgate/crc32`) and bundles platform builds for multiple boards and runtimes into a single Design Index so that the same command or Python code works across boards.

> Looking for the smallest single-repository template to copy for your own project? See [fabricgate/fabricgate-hello](https://github.com/fabricgate/fabricgate-hello).

This catalog is separate from the designs bundled in [nanopynq](https://github.com/fabricgate/nanopynq). nanopynq ships a few designs inside its wheel (`base` for each supported board, plus `sdram`, `ddr3`, `camera` and `camstream`) so that `Overlay("base", board=...)` works offline right after `pip install nanopynq`. New sample and application designs are published here and pulled from FabricGate instead.

## Catalog

| Design | Summary | Platforms | Registry | Build |
| --- | --- | --- | --- | --- |
| [`fabricgate/adder`](designs/adder/) | 32-bit hardware adder with carry output | `tangnano9k/nanopynq`, `tangnano20k/nanopynq` | Published | `nanopynq build` |
| [`fabricgate/blink`](designs/blink/) | Minimal LED blink with no host interface | `shrike-lite/programmer` | Not yet published | manual ([BUILD.md](designs/blink/platforms/shrike-lite-programmer/BUILD.md)) |
| [`fabricgate/button-counter`](designs/button-counter/) | Debounced press counter for two buttons | `tangnano9k/nanopynq`, `tangnano20k/nanopynq` | Published | `nanopynq build` |
| [`fabricgate/chaser`](designs/chaser/) | Autonomous 6-LED chaser with speed and direction control | `tangnano9k/nanopynq`, `tangnano20k/nanopynq` | Published | `nanopynq build` |
| [`fabricgate/crc32`](designs/crc32/) | Hardware CRC-32 calculator matching `zlib.crc32` | `tangnano9k/nanopynq`, `tangnano20k/nanopynq` | Published | `nanopynq build` |
| [`fabricgate/freq-meter`](designs/freq-meter/) | Two-channel frequency counter (internal PWM and an external pin) with a PWM test signal | `tangnano9k/nanopynq`, `tangnano20k/nanopynq` | Published | `nanopynq build` |
| [`fabricgate/hdmi-pattern`](designs/hdmi-pattern/) | DVI/HDMI 640x480@60 test pattern (colour bars or a solid colour) with a frame counter | `tangnano9k/nanopynq`, `tangnano20k/nanopynq` | Published | `nanopynq build` |
| [`fabricgate/mandelbrot`](designs/mandelbrot/) | Fixed-point (Q4.28) Mandelbrot escape-time iterator on DSP multipliers | `tangnano9k/nanopynq`, `tangnano20k/nanopynq` | Published | `nanopynq build` |
| [`fabricgate/pwm`](designs/pwm/) | PWM LED brightness controller and period timer | `tangnano9k/nanopynq`, `tangnano20k/nanopynq` | Published | `nanopynq build` |
| [`fabricgate/reaction-timer`](designs/reaction-timer/) | Reaction speed meter: random wait, LED cue, clock-cycle timing of button S1 | `tangnano9k/nanopynq`, `tangnano20k/nanopynq` | Published | `nanopynq build` |
| [`fabricgate/rgb-led`](designs/rgb-led/) | On-board WS2812 RGB LED controller: solid, rainbow and breathing modes with global brightness | `tangnano20k/nanopynq` | Published | `nanopynq build` |

## Using a design

Pull a design for your board with the FabricGate CLI:

```sh
pip install fabricgate
fabricgate pull fabricgate/pwm:1.1.0 --platform tangnano9k/nanopynq
```

Or open it directly from Python with [nanopynq](https://github.com/fabricgate/nanopynq):

```python
from nanopynq import Overlay

ol = Overlay("fabricgate://fabricgate/pwm:1.1.0", board="tangnano9k")
ol.pwm.write(0x4, 27000)
ol.pwm.write(0x8, 2700)
ol.pwm.write(0x0, 1)
```

For supported boards, you can also open the design version page on [fabricgate.dev](https://fabricgate.dev) in Chrome or Edge to write the bitstream to SRAM over WebUSB and control it in the browser without installing anything.

## Building and packaging locally

Requirements: [uv](https://docs.astral.sh/uv/) and Python 3.11+.

```sh
uv sync
# Build all platforms of one design and assemble dist/pwm/
uv run python scripts/pack.py pwm

# Build and pack every automatically buildable design
uv run python scripts/pack.py --all

# Re-pack without re-running synthesis/PnR (uses existing platforms/*/dist/)
uv run python scripts/pack.py pwm --no-build
```

`scripts/pack.py` builds each configured platform, writes `dist/<design>/` (`fabricgate-index.yaml`, `README.md`, and `<board>/<runtime>/manifest.yaml` plus artifacts), and validates the assembled package with `fabricgate`'s publisher checks.

A platform with `simulation: true` in `design.yaml` is also built with `nanopynq build --sim`, and its package carries a `.wasm`: a simulation of the same Verilog that [fabricgate.dev](https://fabricgate.dev) can run in the browser in place of the board. Building it needs [Verilator](https://verilator.org) and [Emscripten](https://emscripten.org) (`em++`) on `PATH`; CI uses Verilator 5.055 and Emscripten 7.0.3. A design that instantiates vendor primitives (a PLL, HDMI serializers) cannot be simulated.

To publish a packaged design (maintainers with write access to the target namespace):

```sh
fabricgate push dist/pwm
```

## Repository layout

```text
fabricgate-examples/
├── designs/
│   └── <design-name>/               # Board-agnostic design name
│       ├── design.yaml              # Design Index metadata and platform list
│       ├── README.md                # Board-agnostic README displayed on FabricGate
│       ├── rtl/                     # Shared RTL across boards (when applicable)
│       └── platforms/
│           └── <board>-<runtime>/   # Board-specific top.v, constraints, build config or BUILD.md
├── scripts/
│   └── pack.py                      # Multi-platform build and package assembly tool
└── tests/
    ├── test_pack.py                 # Packaging and metadata validation tests
    └── sim/                         # cocotb RTL testbenches for designs/*/rtl (pytest -m sim)
```

The RTL simulations need [Icarus Verilog](https://steveicarus.github.io/iverilog/) on `PATH` (for example `sudo apt-get install iverilog`) and are excluded from a plain `uv run pytest`. Run them with `uv run pytest -m sim`.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for naming rules, versioning conventions (vertical SemVer updates vs. horizontal platform additions), and the clean-license checklist.

## License

MIT. See [LICENSE](LICENSE). Individual designs may carry additional third-party notices in their own directories when applicable.

A published simulation (`.wasm`) also contains runtime code from Verilator (Artistic-2.0), Emscripten, musl and LLVM. See nanopynq's [THIRD_PARTY_NOTICES.md](https://github.com/fabricgate/nanopynq/blob/main/THIRD_PARTY_NOTICES.md) for their notices and licenses.
