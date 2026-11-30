"""cocotb tests for designs/rgb-led/rtl/ws2812.v. The pytest entry point needs iverilog: `pytest -m sim`.

The bit timing is the board's (T0H / T1H / TBIT clocks at 27 MHz); the gap between frames (TRESET) and the animation
tick (TICK) are shortened so a frame takes about 810 clocks. Each frame is decoded from dout clock by clock.
board_timing runs on its own with the RTL's defaults, the values the board is built with."""

from pathlib import Path
from typing import Any

import cocotb
import pytest
import simbus
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge
from simbus import reset, run

T0H, T1H, TBIT, TRESET, TICK = 9, 22, 33, 20, 50
GAP = TBIT - T0H  # the longest low inside a frame (a 0 bit): more than this is the gap between frames
COLOR, MODE, SPEED, BRIGHTNESS = 0x7000, 0x7004, 0x7008, 0x700C


def model(mode: int, color: int, brightness: int, phase: int) -> tuple[int, int, int]:
    """The (green, red, blue) bytes a frame carries."""
    if mode == 1:
        hue = (phase * 3) >> 8
        seg, pos = hue >> 8, hue & 0xFF
        r, g, b = [(255 - pos, pos, 0), (0, 255 - pos, pos), (pos, 0, 255 - pos)][seg]
    else:
        r, g, b = color >> 16 & 0xFF, color >> 8 & 0xFF, color & 0xFF
    if mode == 2:
        x = phase >> 7 & 0xFF
        level = 255 - x if phase & 0x8000 else x
        scale = (brightness + 1) * (level + 1) >> 8
    else:
        scale = brightness + 1
    return g * scale >> 8, r * scale >> 8, b * scale >> 8


async def bus(dut: Any, addr: int, value: int | None = None) -> int:
    """stb held through the ack edge as uartbone_bridge does."""
    return await simbus.bus(dut, addr, value, hold=True)


async def pulses(dut: Any, *, find_gap: bool = True, gap_after: bool = True) -> list[tuple[int, int]]:
    """Each bit's (high, low) clocks on dout. With find_gap, from the next gap on (else from where dout is now low);
    with gap_after, the last low runs to the next frame (the gap), else it is not measured (0)."""
    low = 0
    while find_gap:
        await RisingEdge(dut.clk)
        await ReadOnly()
        low = 0 if int(dut.dout.value) else low + 1
        if low > GAP:
            break
    while not int(dut.dout.value):
        await RisingEdge(dut.clk)
        await ReadOnly()
    out = []
    for i in range(24):
        high = 0
        while int(dut.dout.value):
            high += 1
            await RisingEdge(dut.clk)
            await ReadOnly()
        low = 0
        while not int(dut.dout.value) and (gap_after if i == 23 else low <= GAP):
            low += 1
            await RisingEdge(dut.clk)
            await ReadOnly()
        out.append((high, low))
    return out


def decode(bits: list[tuple[int, int]], gap_after: bool = True) -> tuple[int, int, int]:
    """Checks each bit's timing (and the gap) and returns the (green, red, blue) bytes."""
    value = 0
    for i, (high, low) in enumerate(bits):
        assert high in (T0H, T1H), (i, high)
        if i < 23:
            assert high + low == TBIT, (i, high, low)
        value = value << 1 | (high == T1H)
    if gap_after:
        assert bits[-1][1] >= TBIT - T1H + TRESET, bits[-1]
    return value >> 16, value >> 8 & 0xFF, value & 0xFF


async def frame(dut: Any) -> tuple[int, int, int]:
    """The next whole frame on dout, checking every bit's timing and the gap after it."""
    return decode(await pulses(dut))


async def frame_at(dut: Any, phase: int) -> tuple[int, int, int]:
    """With SPEED 0, the frame computed from `phase` (frames already on their way are skipped)."""
    await FallingEdge(dut.clk)
    dut.phase.value = phase
    await frame(dut)  # may have been worked out before the phase was set
    return await frame(dut)


@cocotb.test()
async def a_fresh_board_sends_black_and_keeps_what_is_written(dut: Any) -> None:
    await reset(dut)
    assert [await bus(dut, a) for a in (COLOR, MODE, SPEED, BRIGHTNESS)] == [0, 0, 0, 255]
    assert await frame(dut) == (0, 0, 0)
    for addr, value, kept in (
        (COLOR, 0xFF12_3456, 0x12_3456),
        (MODE, 0xFFFF_FFFE, 2),
        (SPEED, 0xABCD_1234, 0x1234),
        (BRIGHTNESS, 0x1FF, 0xFF),
    ):
        await bus(dut, addr, value)
        assert await bus(dut, addr) == kept
    assert await bus(dut, 0x7010) == 0  # outside the window: reads 0
    await bus(dut, 0x7010, 0)  # and writes there, or to other IPs, change nothing
    await bus(dut, 0x1000, 0)
    assert [await bus(dut, a) for a in (COLOR, MODE, SPEED, BRIGHTNESS)] == [0x123456, 2, 0x1234, 0xFF]


@cocotb.test()
async def solid_colours_go_out_green_red_blue_msb_first(dut: Any) -> None:
    await reset(dut)
    for color in (0x123456, 0xFF0000, 0x00FF00, 0x0000FF, 0xFFFFFF, 0x800001):
        await bus(dut, COLOR, color)
        await frame(dut)
        assert await frame(dut) == model(0, color, 255, 0), hex(color)


@cocotb.test()
async def brightness_scales_every_channel(dut: Any) -> None:
    await reset(dut)
    await bus(dut, COLOR, 0xFF8040)
    for brightness in (0, 1, 31, 128, 254, 255):
        await bus(dut, BRIGHTNESS, brightness)
        await frame(dut)
        assert await frame(dut) == model(0, 0xFF8040, brightness, 0), brightness
    await bus(dut, MODE, 3)  # 3 behaves as solid
    assert await frame_at(dut, 0x4000) == model(0, 0xFF8040, 255, 0)


@cocotb.test()
async def rainbow_and_breathing_follow_the_phase(dut: Any) -> None:
    await reset(dut)
    await bus(dut, COLOR, 0x40C0FF)
    await bus(dut, BRIGHTNESS, 200)
    phases = [0, 1, 0x00FF, 0x5555, 0x5556, 0x7FFF, 0x8000, 0xAAAA, 0xC000, 0xFFFF, 0x1234, 0x9876]
    for mode in (1, 2):
        await bus(dut, MODE, mode)
        for phase in phases:
            assert await frame_at(dut, phase) == model(mode, 0x40C0FF, 200, phase), (mode, hex(phase))


@cocotb.test()
async def the_phase_moves_on_by_speed_every_tick(dut: Any) -> None:
    await reset(dut)
    await bus(dut, SPEED, 1000)
    await RisingEdge(dut.clk)
    p0 = int(dut.phase.value)
    await ClockCycles(dut.clk, 70 * TICK)
    assert (int(dut.phase.value) - p0) % 65536 == 70 * 1000 % 65536  # and it wraps
    await bus(dut, SPEED, 0)
    held = int(dut.phase.value)
    await ClockCycles(dut.clk, 5 * TICK)
    assert int(dut.phase.value) == held


@cocotb.test()
async def a_frame_on_its_way_is_not_changed_and_the_next_one_is_new(dut: Any) -> None:
    await reset(dut)
    await bus(dut, COLOR, 0x0000FF)
    await frame(dut)
    await frame(dut)
    await RisingEdge(dut.sending)
    on_its_way = cocotb.start_soon(pulses(dut, find_gap=False, gap_after=False))
    await ClockCycles(dut.clk, 5 * TBIT)  # in the middle of the green byte
    await bus(dut, COLOR, 0xFF0000)
    await bus(dut, BRIGHTNESS, 10)
    assert decode(await on_its_way, gap_after=False) == model(0, 0x0000FF, 255, 0)  # as it started
    assert await frame(dut) == model(0, 0xFF0000, 10, 0)  # the very next frame: the new settings, whole


@cocotb.test()
async def board_timing_meets_the_ws2812_datasheets(dut: Any) -> None:
    """Run with the RTL's defaults: the pulses in ns at 27 MHz against the windows the code is written to (original
    WS2812B +-150 ns, WS2812(B)-2020 T0H 220-380 / T1L 220-420 ns) and the newer parts' reset time of 280 us."""
    ns = 1e9 / 27e6
    await reset(dut)
    await bus(dut, COLOR, 0xA5C30F)  # both bit values in every byte
    await frame(dut)
    bits = await pulses(dut)
    for i, (high, low) in enumerate(bits):
        one = (0xC3A50F >> (23 - i)) & 1  # sent green, red, blue
        if one:
            assert 650 <= high * ns <= 950, (i, high * ns)
            assert i == 23 or 300 <= low * ns <= 420, (i, low * ns)
        else:
            assert 250 <= high * ns <= 380, (i, high * ns)
            assert i == 23 or 700 <= low * ns <= 1000, (i, low * ns)
    assert bits[-1][1] * ns >= 280_000, bits[-1][1] * ns


@pytest.mark.sim
def test_sim_ws2812(tmp_path: Path) -> None:
    params = {"BASE": 0x7000, "T0H": T0H, "T1H": T1H, "TBIT": TBIT, "TRESET": TRESET, "TICK": TICK}
    run("rgb-led", "ws2812", params, tmp_path, test_filter=r"\.(?!board_)")


@pytest.mark.sim
def test_sim_ws2812_board_timing(tmp_path: Path) -> None:
    run("rgb-led", "ws2812", {"BASE": 0x7000}, tmp_path, test_filter=r"\.board_")
