"""cocotb tests for designs/mandelbrot/rtl/mandelbrot.v. The pytest entry point needs iverilog: `pytest -m sim`.

Every result is compared with `reference`, the fixed-point model the design's README gives for checking a board."""

from pathlib import Path
from typing import Any

import cocotb
import pytest
import simbus
from cocotb.triggers import ClockCycles
from simbus import reset, run

CX, CY, MAX_ITER, STATUS, ITER = (0x7000 + 4 * i for i in range(5))
MASK = 0xFFFF_FFFF


def fix(v: float) -> int:
    """A number as a signed Q4.28 integer."""
    return round(v * (1 << 28))


def reference(cx: int, cy: int, max_iter: int) -> int:
    x = y = 0
    for n in range(max_iter):
        xx, yy, xy = x * x, y * y, x * y
        if xx + yy > 4 << 56:
            return n
        x, y = ((xx - yy) >> 28) + cx, (xy >> 27) + cy
    return max_iter


async def bus(dut: Any, addr: int, value: int | None = None) -> int:
    """stb held through the ack edge as uartbone_bridge does."""
    return await simbus.bus(dut, addr, value, hold=True)


async def iterations(dut: Any, cx: int, cy: int) -> int:
    """What the README's loop does for one point: write CX, then CY (the start), wait for busy to clear, read ITER."""
    await bus(dut, CX, cx & MASK)
    await bus(dut, CY, cy & MASK)
    for _ in range(10_000):
        if not await bus(dut, STATUS):
            return await bus(dut, ITER)
    raise AssertionError("still busy")


@cocotb.test()
async def a_fresh_board_reads_zeros_and_keeps_what_is_written(dut: Any) -> None:
    await reset(dut)
    assert [await bus(dut, a) for a in (CX, CY, MAX_ITER, STATUS, ITER)] == [0] * 5
    await bus(dut, MAX_ITER, 0xABCD_1234)  # 16 bits
    await bus(dut, CX, 0x8765_4321)
    await bus(dut, CY, 0xF00D_CAFE)
    assert [await bus(dut, a) for a in (CX, CY, MAX_ITER)] == [0x8765_4321, 0xF00D_CAFE, 0x1234]
    await ClockCycles(dut.clk, 10)  # |c| > 2: escapes after one iteration
    await bus(dut, STATUS, 1)
    await bus(dut, ITER, 99)
    assert await bus(dut, STATUS) == 0 and await bus(dut, ITER) == 1  # read-only: writes do nothing
    assert await bus(dut, 0x7014) == 0  # outside the window: reads 0


@cocotb.test()
async def a_grid_matches_the_reference(dut: Any) -> None:
    await reset(dut)
    await bus(dut, MAX_ITER, 48)
    for row in range(10):
        for col in range(16):
            cx, cy = fix(-2.2 + col * 0.2), fix(1.2 - row * 0.25)
            assert await iterations(dut, cx, cy) == reference(cx, cy, 48), (col, row)


@cocotb.test()
async def edge_points_match_the_reference(dut: Any) -> None:
    await reset(dut)
    await bus(dut, MAX_ITER, 200)
    points = [
        (0, 0),  # never escapes
        (fix(-2), 0),  # |z|^2 stays exactly 4: "> 4" never holds
        (fix(2), 0),  # z = 2, then 6: escapes after the second iteration
        (fix(0.25), 0),  # the cusp: converges, slowly
        (fix(-0.75), fix(0.1)),  # near the neck between the two bulbs: escapes after 33
        (fix(-0.7436447860), fix(0.1318252536)),  # close to the boundary, still inside after 200
        (-(1 << 31), -(1 << 31)),  # -8 - 8i, the most negative values
        ((1 << 31) - 1, (1 << 31) - 1),  # just under 8 + 8i
        (1, -1),  # one LSB from 0
    ]
    for cx, cy in points:
        assert await iterations(dut, cx, cy) == reference(cx, cy, 200), (cx, cy)


@cocotb.test()
async def the_rounding_is_bit_exact(dut: Any) -> None:
    """Points where 400 iterations amplify the lowest bit: rounding to nearest instead of down, shifting before the
    subtraction, doubling after the shift, or floats all give other counts here (the grid cannot tell them apart).
    The design's README checks a board with the first three."""
    await reset(dut)
    await bus(dut, MAX_ITER, 400)
    points = [
        (-198055630, 49127880, 242),
        (-200407173, 29575077, 366),
        (-195470037, 52377980, 189),
        (1 << 29, 1, 1),  # |c|^2 = 4 + 2^-56: escapes only if the test is exactly "> 4"
    ]
    for cx, cy, want in points:
        assert reference(cx, cy, 400) == want
        assert await iterations(dut, cx, cy) == want, (cx, cy)


@cocotb.test()
async def max_iter_bounds_the_count(dut: Any) -> None:
    await reset(dut)
    for limit in (0, 1, 2):
        await bus(dut, MAX_ITER, limit)
        assert await iterations(dut, 0, 0) == limit
    await bus(dut, MAX_ITER, 0xFFFF)  # the largest limit: two clocks an iteration, so it needs 2 * 65535 clocks
    await bus(dut, CY, 0)
    await ClockCycles(dut.clk, 2 * 0xFFFF - 50)
    assert await bus(dut, STATUS) == 1
    await ClockCycles(dut.clk, 100)
    assert await bus(dut, STATUS) == 0 and await bus(dut, ITER) == 0xFFFF


@cocotb.test()
async def cx_and_max_iter_are_taken_at_the_start_and_cy_starts_over(dut: Any) -> None:
    await reset(dut)
    await bus(dut, MAX_ITER, 1000)
    await bus(dut, CX, 0)
    await bus(dut, CY, 0)  # c = 0: busy for 2000 clocks
    await bus(dut, CX, fix(1))  # the next point, written while busy
    await bus(dut, MAX_ITER, 5)
    assert await bus(dut, STATUS) == 1
    await ClockCycles(dut.clk, 2100)
    assert await bus(dut, STATUS) == 0 and await bus(dut, ITER) == 1000  # the running calculation kept c = 0
    await bus(dut, MAX_ITER, 1000)
    await bus(dut, CX, 0)
    await bus(dut, CY, 0)
    await ClockCycles(dut.clk, 100)
    await bus(dut, CX, fix(1))
    await bus(dut, CY, 0)  # a CY write while busy starts over, now with c = 1
    assert await iterations(dut, fix(1), 0) == reference(fix(1), 0, 1000) == 3


@pytest.mark.sim
def test_sim_mandelbrot(tmp_path: Path) -> None:
    run("mandelbrot", "mandelbrot", {"BASE": 0x7000}, tmp_path)
