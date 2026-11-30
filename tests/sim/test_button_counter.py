"""cocotb tests for designs/button-counter/rtl/button_counter.v. The pytest entry point needs iverilog:
`pytest -m sim`. The simulation filters bounce over DEBOUNCE = 10 clocks (20 ms at 27 MHz on the board)."""

from pathlib import Path
from typing import Any

import cocotb
import pytest
from cocotb.triggers import ClockCycles, FallingEdge
from simbus import bus, reset, run

DEBOUNCE = 10
COUNT0, COUNT1 = 0x7000, 0x7004


async def start(dut: Any) -> None:
    dut.pressed.value = 0
    await reset(dut)


async def level(dut: Any, button: int, value: int, clocks: int) -> None:
    await FallingEdge(dut.clk)
    dut.pressed.value = (int(dut.pressed.value) & ~(1 << button)) | (value << button)
    await ClockCycles(dut.clk, clocks)


async def bounce(dut: Any, button: int, settle: int, clocks: int = 3, times: int = 6) -> None:
    """The contact chatters (each level shorter than DEBOUNCE), then settles."""
    for k in range(times):
        await level(dut, button, k % 2, clocks)
    await level(dut, button, settle, 3 * DEBOUNCE)


async def counts(dut: Any) -> tuple[int, int]:
    return await bus(dut, COUNT0), await bus(dut, COUNT1)


@cocotb.test()
async def a_press_counts_once_and_a_release_does_not(dut: Any) -> None:
    await start(dut)
    assert await counts(dut) == (0, 0)  # what the notebook's first cell shows on a fresh board
    await level(dut, 0, 1, 3 * DEBOUNCE)
    assert await counts(dut) == (1, 0)
    await level(dut, 0, 0, 3 * DEBOUNCE)
    assert await counts(dut) == (1, 0)


@cocotb.test()
async def bounce_is_not_counted(dut: Any) -> None:
    await start(dut)
    await bounce(dut, 0, settle=1)
    assert await counts(dut) == (1, 0)
    await bounce(dut, 0, settle=0)  # chatter on release
    assert await counts(dut) == (1, 0)


@cocotb.test()
async def a_level_counts_only_after_debounce_clocks(dut: Any) -> None:
    """The boundary: DEBOUNCE - 1 clocks pressed is not a press, DEBOUNCE clocks is (the sync flops only delay)."""
    await start(dut)
    await level(dut, 1, 1, DEBOUNCE - 1)
    await level(dut, 1, 0, 3 * DEBOUNCE)
    assert await counts(dut) == (0, 0)
    await level(dut, 1, 1, DEBOUNCE)
    await level(dut, 1, 0, 3 * DEBOUNCE)
    assert await counts(dut) == (0, 1)


@cocotb.test()
async def short_pulses_do_not_add_up(dut: Any) -> None:
    """Each return to the stable level restarts the wait, so short pulses never sum to a press."""
    await start(dut)
    for _ in range(4):
        await level(dut, 1, 1, DEBOUNCE - 2)
        await level(dut, 1, 0, 3)
    await level(dut, 1, 0, 3 * DEBOUNCE)
    assert await counts(dut) == (0, 0)
    await bounce(dut, 0, settle=1, times=30)  # a long chatter: 45 clocks on each side in total
    assert await counts(dut) == (1, 0)


@cocotb.test()
async def the_buttons_count_apart_and_writes_are_ignored(dut: Any) -> None:
    await start(dut)
    for _ in range(2):
        await level(dut, 1, 1, 2 * DEBOUNCE)
        await level(dut, 1, 0, 2 * DEBOUNCE)
    await level(dut, 0, 1, 2 * DEBOUNCE)
    await level(dut, 0, 0, 2 * DEBOUNCE)
    assert await counts(dut) == (1, 2)
    await bus(dut, COUNT0, 99)
    assert await counts(dut) == (1, 2)
    assert await bus(dut, 0x7008) == 0  # outside the window: reads 0


@pytest.mark.sim
def test_sim_button_counter(tmp_path: Path) -> None:
    run("button-counter", "button_counter", {"BASE": 0x7000, "DEBOUNCE": DEBOUNCE}, tmp_path)
