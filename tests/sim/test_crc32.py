"""cocotb tests for designs/crc32/rtl/crc32.v. The pytest entry point needs iverilog: `pytest -m sim`."""

import random
import zlib
from pathlib import Path
from typing import Any

import cocotb
import pytest
import simbus
from simbus import reset, run

INIT, DATA, CRC, LENGTH = 0x7000, 0x7004, 0x7008, 0x700C


async def bus(dut: Any, addr: int, value: int | None = None) -> int:
    """stb held through the ack edge as uartbone_bridge does: DATA must take each write once."""
    return await simbus.bus(dut, addr, value, hold=True)


async def feed(dut: Any, data: bytes) -> tuple[int, int]:
    await bus(dut, INIT, 0)
    for b in data:
        await bus(dut, DATA, b)
    return await bus(dut, CRC), await bus(dut, LENGTH)


@cocotb.test()
async def the_check_value(dut: Any) -> None:
    await reset(dut)
    assert (await bus(dut, CRC), await bus(dut, LENGTH)) == (0, 0)  # the first cell, on a fresh board: crc32(b"")
    assert await feed(dut, b"123456789") == (0xCBF43926, 9)


@cocotb.test()
async def matches_zlib_on_random_bytes(dut: Any) -> None:
    await reset(dut)
    rng = random.Random(1602)
    for n in (1, 2, 7, 64, 300):
        data = bytes(rng.randrange(256) for _ in range(n))
        assert await feed(dut, data) == (zlib.crc32(data), n), n


@cocotb.test()
async def init_starts_over_and_only_the_low_byte_counts(dut: Any) -> None:
    await reset(dut)
    await feed(dut, b"abc")
    await bus(dut, INIT, 1)
    assert (await bus(dut, CRC), await bus(dut, LENGTH)) == (0, 0)
    await bus(dut, DATA, 0xFFFF_FF41)  # only 0x41 ("A") is taken
    assert (await bus(dut, CRC), await bus(dut, LENGTH)) == (zlib.crc32(b"A"), 1)
    assert await bus(dut, INIT) == 0 and await bus(dut, DATA) == 0  # write-only: read 0
    await bus(dut, CRC, 5)
    await bus(dut, LENGTH, 5)
    assert (await bus(dut, CRC), await bus(dut, LENGTH)) == (zlib.crc32(b"A"), 1)  # read-only: writes do nothing
    assert await bus(dut, 0x7010) == 0  # outside the window: reads 0
    await bus(dut, 0x1000, 0x3F)  # writes to other IPs (here the LEDs' address) leave the CRC alone
    await bus(dut, 0x1004, 0x42)
    await bus(dut, 0x7010, 0x42)
    assert (await bus(dut, CRC), await bus(dut, LENGTH)) == (zlib.crc32(b"A"), 1)


@pytest.mark.sim
def test_sim_crc32(tmp_path: Path) -> None:
    run("crc32", "crc32", {"BASE": 0x7000}, tmp_path)
