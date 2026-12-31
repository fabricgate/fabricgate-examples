"""cocotb tests for designs/blink/rtl/blink.v. The pytest entry point needs iverilog: `pytest -m sim`.

blink has no bus, so these tests drive clk and rst_n themselves. The simulation runs with HALF_PERIOD = 4."""

from pathlib import Path
from typing import Any

import cocotb
import pytest
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge
from simbus import run

HALF_PERIOD = 4


async def leds(dut: Any, clocks: int) -> list[int]:
    """led after each of the next `clocks` rising edges, sampled at the falling edge that follows."""
    seen = []
    for _ in range(clocks):
        await FallingEdge(dut.clk)
        seen.append(int(dut.led.value))
    return seen


async def start_in_reset(dut: Any) -> None:
    """Starts a 50 MHz clock and holds rst_n low for two clocks, which leaves the test at a falling edge."""
    dut.rst_n.value = 0
    Clock(dut.clk, 20, unit="ns").start()
    await ClockCycles(dut.clk, 2)  # rising edges: the clock's very first change may count as a falling edge
    await FallingEdge(dut.clk)


def blinking(half_periods: int) -> list[int]:
    """led after each clock from reset: off until the HALF_PERIOD-th clock, then toggling every HALF_PERIOD."""
    return [(n // HALF_PERIOD) % 2 for n in range(1, half_periods * HALF_PERIOD + 1)]


@cocotb.test()
async def led_is_off_in_reset(dut: Any) -> None:
    await start_in_reset(dut)
    assert await leds(dut, 3 * HALF_PERIOD) == [0] * (3 * HALF_PERIOD)


@cocotb.test()
async def led_toggles_every_half_period(dut: Any) -> None:
    await start_in_reset(dut)
    dut.rst_n.value = 1
    assert await leds(dut, 6 * HALF_PERIOD) == blinking(6)


@cocotb.test()
async def reset_turns_the_led_off_and_restarts_the_period(dut: Any) -> None:
    await start_in_reset(dut)
    dut.rst_n.value = 1
    assert (await leds(dut, HALF_PERIOD + 2))[-1] == 1  # on, and part way through the period
    dut.rst_n.value = 0
    assert await leds(dut, 2) == [0, 0]
    dut.rst_n.value = 1
    assert await leds(dut, 4 * HALF_PERIOD) == blinking(4)  # a kept count would toggle early


@pytest.mark.sim
def test_sim_blink(tmp_path: Path) -> None:
    run("blink", "blink", {"HALF_PERIOD": HALF_PERIOD, "COUNTER_WIDTH": 3}, tmp_path)
