"""Shared helpers for the cocotb RTL testbenches in tests/sim/. Running them needs Icarus Verilog: `pytest -m sim`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

HERE = Path(__file__).resolve().parent
DESIGNS = HERE.parent.parent / "designs"


async def bus(dut: Any, addr: int, value: int | None = None, *, hold: bool = False) -> int:
    """One bus access at byte address `addr` (a write if `value` is given); returns bus_dat_r at the ack.

    `hold` keeps stb through the clock that saw ack, as uartbone_bridge does (so a write must be taken only once)."""
    await FallingEdge(dut.clk)
    dut.bus_adr.value = addr >> 2
    dut.bus_we.value = value is not None
    dut.bus_dat_w.value = value or 0
    dut.bus_stb.value = 1
    for _ in range(20):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.bus_ack.value):
            got = int(dut.bus_dat_r.value)
            break
    else:
        raise TimeoutError(f"no ack for 0x{addr:x}")
    if hold:
        await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.bus_stb.value = 0
    dut.bus_we.value = 0
    return got


async def reset(dut: Any) -> None:
    """Starts a 100 MHz clock on dut.clk, idles the bus and holds rst for 4 clocks."""
    Clock(dut.clk, 10, unit="ns").start()
    dut.bus_stb.value = 0
    dut.bus_we.value = 0
    dut.bus_adr.value = 0
    dut.bus_dat_w.value = 0
    dut.rst.value = 1
    await ClockCycles(dut.clk, 4)
    dut.rst.value = 0


def run(
    design: str, toplevel: str, parameters: dict[str, int], build_dir: Path, test_filter: str | None = None
) -> None:
    """Builds designs/<design>/rtl/<toplevel>.v with Icarus and runs the cocotb tests in test_<toplevel>.py.

    `test_filter` (a regular expression searched in "module.test") runs only the tests it matches."""
    from cocotb_tools.runner import get_runner

    runner = get_runner("icarus")
    runner.build(
        sources=[DESIGNS / design / "rtl" / f"{toplevel}.v"],
        hdl_toplevel=toplevel,
        build_dir=build_dir,
        always=True,
        build_args=["-g2005"],
        parameters=parameters,
        timescale=("1ns", "1ps"),
    )
    try:
        runner.test(
            hdl_toplevel=toplevel,
            test_module=f"test_{toplevel}",
            test_dir=HERE,
            build_dir=build_dir,
            results_xml=str(build_dir / "results.xml"),
            timescale=("1ns", "1ps"),
            test_filter=test_filter,
        )
    except SystemExit as e:
        pytest.fail(f"cocotb tests failed (see the log above): {e}")
