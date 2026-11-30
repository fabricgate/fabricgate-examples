"""cocotb tests for designs/reaction-timer/rtl/reaction_timer.v. The pytest entry point needs iverilog: `pytest -m sim`.

The simulation waits MIN_WAIT = 20 clocks plus a random 0..15 (RAND_BITS = 4) before go."""

from pathlib import Path
from typing import Any

import cocotb
import pytest
import simbus
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge
from simbus import reset, run

MIN_WAIT, RAND_BITS = 20, 4
CTRL, STATUS, CYCLES, BEST = 0x7000, 0x7004, 0x7008, 0x700C
IDLE, WAITING, GO, DONE, FOUL = range(5)
SYNC = 2  # the press is seen through two flip-flops


async def bus(dut: Any, addr: int, value: int | None = None) -> int:
    """stb held through the ack edge as uartbone_bridge does."""
    return await simbus.bus(dut, addr, value, hold=True)


async def start(dut: Any) -> None:
    dut.pressed.value = 0
    await reset(dut)


async def press(dut: Any, value: int) -> None:
    await FallingEdge(dut.clk)
    dut.pressed.value = value


async def round_of(dut: Any, clocks: int) -> int:
    """Starts a round, presses `clocks` clocks after go and releases; returns CYCLES."""
    await bus(dut, CTRL, 1)
    await RisingEdge(dut.go)
    await ClockCycles(dut.clk, clocks)
    await press(dut, 1)
    await ClockCycles(dut.clk, SYNC + 2)
    await press(dut, 0)
    assert await bus(dut, STATUS) == DONE
    return await bus(dut, CYCLES)


@cocotb.test()
async def a_fresh_board_is_idle(dut: Any) -> None:
    await start(dut)
    assert [await bus(dut, a) for a in (CTRL, STATUS, CYCLES, BEST)] == [0, IDLE, 0, 0]
    assert int(dut.armed.value) == 0 and int(dut.go.value) == 0
    assert await bus(dut, 0x7010) == 0  # outside the window: reads 0


@cocotb.test()
async def a_round_counts_the_clocks_from_go_to_the_press(dut: Any) -> None:
    await start(dut)
    await bus(dut, CTRL, 1)
    assert await bus(dut, STATUS) == WAITING and int(dut.armed.value) == 1 and int(dut.go.value) == 0
    await RisingEdge(dut.go)
    assert await bus(dut, STATUS) == GO and int(dut.armed.value) == 1
    await press(dut, 1)
    await ClockCycles(dut.clk, 4)
    assert int(dut.go.value) == 0 and int(dut.armed.value) == 0  # the LEDs go back to the leds GPIO
    await press(dut, 0)
    for clocks in (100, 37, 250):
        cycles = await round_of(dut, clocks)
        assert cycles == clocks + SYNC, (clocks, cycles)
    await bus(dut, CYCLES, 5)
    await bus(dut, STATUS, 0)
    assert await bus(dut, CYCLES) == cycles and await bus(dut, STATUS) == DONE  # read-only: writes do nothing


@cocotb.test()
async def best_keeps_the_fastest_until_cleared(dut: Any) -> None:
    await start(dut)
    fast = await round_of(dut, 50)
    await round_of(dut, 300)
    assert await bus(dut, BEST) == fast
    slow = await round_of(dut, 400)
    await bus(dut, CTRL, 0b10)  # clear best only
    assert await bus(dut, BEST) == 0 and await bus(dut, CYCLES) == slow and await bus(dut, STATUS) == DONE
    assert await bus(dut, BEST) == 0
    again = await round_of(dut, 200)
    assert await bus(dut, BEST) == again


@cocotb.test()
async def pressing_early_is_a_foul(dut: Any) -> None:
    await start(dut)
    cycles = await round_of(dut, 80)
    await bus(dut, CTRL, 1)
    await ClockCycles(dut.clk, MIN_WAIT // 2)  # well before go
    await press(dut, 1)
    await ClockCycles(dut.clk, SYNC + 1)
    assert await bus(dut, STATUS) == FOUL and int(dut.armed.value) == 0
    assert await bus(dut, CYCLES) == cycles and await bus(dut, BEST) == cycles  # a foul leaves both
    await bus(dut, CTRL, 1)  # holding the button when the round starts is a foul at once
    assert await bus(dut, STATUS) == FOUL


@cocotb.test()
async def the_wait_is_random_within_its_range(dut: Any) -> None:
    await start(dut)
    waits = []
    for _ in range(12):
        await bus(dut, CTRL, 1)
        n = 0
        while not int(dut.go.value):
            await RisingEdge(dut.clk)
            n += 1
        waits.append(n)
        await bus(dut, CTRL, 0b10)  # a write without [0] does not start, so go stays until the next round
        assert await bus(dut, STATUS) == GO
    # n counts from the clock after the bus access that started the round
    assert all(MIN_WAIT - 2 <= n <= MIN_WAIT + 2**RAND_BITS + 2 for n in waits), waits
    assert max(waits) - min(waits) > 2 ** (RAND_BITS - 1), waits  # uses the whole random range, not part of it


@cocotb.test()
async def a_start_restarts_a_round_in_progress(dut: Any) -> None:
    await start(dut)
    await bus(dut, CTRL, 1)
    await RisingEdge(dut.go)
    await bus(dut, CTRL, 1)
    assert await bus(dut, STATUS) == WAITING and int(dut.go.value) == 0
    assert await round_of(dut, 60) == 60 + SYNC


@cocotb.test()
async def cycles_stop_at_the_top_instead_of_wrapping(dut: Any) -> None:
    """2^32 clocks is 159 s on the board; here the count is pushed close to the top to see it stop there."""
    await start(dut)
    await bus(dut, CTRL, 1)
    await RisingEdge(dut.go)
    await FallingEdge(dut.clk)
    dut.count.value = 0xFFFF_FFF0
    await ClockCycles(dut.clk, 40)
    await press(dut, 1)
    await ClockCycles(dut.clk, SYNC + 1)
    assert await bus(dut, STATUS) == DONE and await bus(dut, CYCLES) == 0xFFFF_FFFF


@pytest.mark.sim
def test_sim_reaction_timer(tmp_path: Path) -> None:
    run("reaction-timer", "reaction_timer", {"BASE": 0x7000, "MIN_WAIT": MIN_WAIT, "RAND_BITS": RAND_BITS}, tmp_path)
