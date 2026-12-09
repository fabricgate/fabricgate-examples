# Contributing to fabricgate-examples

Thank you for helping grow the official FabricGate design catalog.

## Where a design belongs

- **Here (`fabricgate/fabricgate-examples`)**: new sample and application designs, including browser-ready multi-board designs such as a UART `fabricgate/base`.
- **[`fabricgate/nanopynq`](https://github.com/fabricgate/nanopynq)**: the offline board bring-up designs bundled into the nanopynq wheel (`src/nanopynq/data/designs/`). New bundled designs there are limited to the `base` design for a newly supported board.

## Naming and multi-platform rules

1. **Use board-agnostic design names** (`designs/<name>` -> `fabricgate/<name>`):
   - Do not put board or vendor names in the design name (use `fabricgate/pwm`, not `fabricgate/tangnano9k-pwm`).
   - Board and runtime selection belongs in `platforms` (`<board_id>/<runtime>`).
2. **Keep interfaces consistent across platforms**:
   - For `nanopynq` designs, platforms grouped under one design should expose the same IP names and register map (and the same `design_id`, unless a physical difference such as LED count requires `allow_different_design_id: true` in `design.yaml`).
   - For `programmer`, `pynq`, and `linux-fpgamgr` designs, platforms grouped under one design should provide the same user-visible functionality.
3. **Write board-agnostic READMEs**:
   - Document what the circuit does, its IP/register map, and how to try it.
   - Let FabricGate's platform list serve as the source of truth for supported boards rather than hardcoding a board matrix in every README.

## Versioning conventions (vertical vs. horizontal updates)

- **Horizontal update** (porting the same functionality and register map to an additional board or runtime):
  - Prefer appending the new platform to the existing version (`POST .../versions/{version}/platforms/{board_id}/{runtime}`) once incremental publish is available in the workflow, so existing board users do not get noisy version bumps for unchanged bitstreams.
- **Vertical update** (new features, bug fixes, register/IP changes, or significant documentation changes):
  - Bump SemVer (`PATCH` for fixes, `MINOR` for backward-compatible additions, `MAJOR` for breaking register/interface changes).
  - Publish **all supported platforms together** under the new version so the latest version does not drop existing boards. Unchanged manually built platforms can reuse their previous artifacts.

## Build modes in `design.yaml`

Each entry in `platforms` specifies a `build` mode:

- `nanopynq`: built reproducibly with `nanopynq build` using open-source YoWASP toolchains.
  - Add `simulation: true` to also build and publish the browser simulation of the platform (`nanopynq build --sim`). The top is simulated as it is, with `clk`, `uart_rx`, `uart_tx`, `led` and `btn` connected; other inputs are held at 0.
  - Add `notebook: <relative-path.ipynb>` to publish a Jupyter notebook alongside the platform (requires `fabricgate>=0.12.0`).
  - Add `ui: <relative-path.fgui.json>` to publish a declarative UI definition (`fabricgate-ui/v1`, <= 256 KiB) alongside the platform (requires `fabricgate>=0.13.0`).
- `manual`: built with external or vendor tools (for example GUI-only toolchains or Vivado). Commit the HDL sources, constraints, and a `BUILD.md` documenting exact tool versions and steps; do **not** commit large binary bitstreams to Git. Supply the built artifacts locally via `scripts/pack.py <design> --artifact-dir <board>/<runtime>=<path>`.

## Clean-license checklist

Before opening a pull request that adds or updates a design, verify:

1. Every HDL source, constraint file, and script is original or under an OSI-approved license compatible with binary redistribution.
2. No proprietary vendor board files, restricted IP cores, or non-redistributable vendor assets are committed or bundled into the bitstream.
3. `design.yaml` declares an accurate SPDX `license` expression and any third-party attribution is included in the design directory.
4. All open-toolchain builds pass `uv run python scripts/pack.py <design>` and `uv run pytest`.
5. Designs with their own RTL under `rtl/` add a cocotb testbench as `tests/sim/test_<module>.py` (using the shared helpers in `tests/sim/simbus.py`) that passes `uv run pytest -m sim`.
