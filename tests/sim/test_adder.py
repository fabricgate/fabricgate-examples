"""cocotb tests for designs/adder/rtl/adder.v. The pytest entry point needs iverilog: `pytest -m sim`."""

from pathlib import Path
from typing import Any

import cocotb
import pytest
from simbus import bus, reset, run


@cocotb.test()
async def adds_and_carries(dut: Any) -> None:
    await reset(dut)
    await bus(dut, 0x7000, 3)
    await bus(dut, 0x7004, 4)
    assert await bus(dut, 0x7008) == 7 and await bus(dut, 0x700C) == 0
    await bus(dut, 0x7000, 0xFFFF_FFFF)
    await bus(dut, 0x7004, 2)
    assert await bus(dut, 0x7008) == 1 and await bus(dut, 0x700C) == 1
    assert await bus(dut, 0x7000) == 0xFFFF_FFFF  # a reads back what was written
    await bus(dut, 0x7008, 99)
    assert await bus(dut, 0x7008) == 1  # sum is ro: a write changes nothing


@pytest.mark.sim
def test_sim_adder(tmp_path: Path) -> None:
    run("adder", "adder", {"BASE": 0x7000}, tmp_path)
