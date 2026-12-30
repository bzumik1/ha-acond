"""Acond heat pump register discovery and single-register commands."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from modbus_connection import (
    IllegalDataAddressError,
    IllegalDataValueError,
    ModbusError,
)

if TYPE_CHECKING:
    from modbus_connection import ModbusUnit

_INPUT: Final = 30001
_HOLDING: Final = 40001
_MODE: Final = 40006
_MODE_BITS: Final = {
    "auto": 1,
    "heat_pump": 2,
    "backup": 4,
    "off": 8,
    "cooling": 16,
}
# Solar, pool and summer/winter. Never echo acknowledgement or reserved bits.
_STABLE_FLAGS: Final = 0x01C0
_MODE_MASK: Final = 0x001F
_ACK: Final = 0x0020

# Only user settings with unambiguous units across models. Exclude injected
# sensor readings, compressor limits (RPM vs W), manual actuators and PLC reset.
_LIMITS: Final = {
    40001: (100, 300),
    40003: (100, 300),
    40005: (100, 460),
    40007: (0, 2),
    40008: (100, 650),
    40012: (100, 500),
    40013: (150, 300),
    40018: (0, 1),
    40019: (0, 1440),
    40020: (0, 1440),
}


def _valid_mode(word: int) -> bool:
    """Require one active mode and no undocumented bits in TC_set."""
    return word & _MODE_MASK in _MODE_BITS.values() and not word & ~(
        _MODE_MASK | _ACK | _STABLE_FLAGS
    )


def _has_feedback(inputs: dict[int, int], holding: dict[int, int]) -> bool:
    """Authorize controls only on a plausible, contiguous controller image.

    The short maps lack mode or regulation feedback. On padded v1.3 devices
    the odd offsets (actual temperatures and TC_set) can all read as zero.
    Neither layout is safe to address as a writable modern controller.
    """
    return (
        _valid_mode(holding[_MODE])
        and holding.get(40007) in (0, 1, 2)
        and inputs.get(30014) in (0, 1, 3, 4, 5, 6)
        and inputs.get(30015) in (0, 1, 2)
        and inputs[30007] <= 0x1FFF
        and 100 <= inputs[30001] <= 300
        and 100 <= inputs[30005] <= 460
        and (0 < inputs[30002] <= 500 or 0 < inputs[30006] <= 900)
    )


class AcondError(Exception):
    """The controller did not return a usable response."""


@dataclass(frozen=True, slots=True)
class Snapshot:
    """Raw unsigned words keyed by the full Acond 30001/40001 numbers.

    Each poll returns fresh dictionaries. Multiword values retain wire order.
    Profile identifies the detected layout, not a specific heat pump model.
    """

    inputs: dict[int, int]
    holding: dict[int, int]
    profile: str


class AcondDevice:
    """Use a caller-owned Modbus unit for all exchanges with one heat pump.

    Auto discovers the supported blocks on the first successful read. Legacy
    limits polling to the EVI map. Extended requires the 2.34 input map
    and also accepts all-zero extensions. The 2018 v1.3 map requires
    explicit selection and is read-only. Recreate after a firmware change.
    """

    def __init__(self, unit: ModbusUnit, profile: str = "auto") -> None:
        if profile not in ("auto", "legacy", "extended", "v13"):
            raise ValueError(f"Unknown Acond profile {profile!r}")
        self._unit = unit
        self._profile = profile
        self._lock = asyncio.Lock()
        self._blocks: tuple[tuple[int, int], ...] = ()
        self._writable: frozenset[int] = frozenset()

    async def read(self) -> Snapshot:
        """Read a complete snapshot, serializing polls and commands."""
        async with self._lock:
            return await self._poll()

    async def _poll(self) -> Snapshot:
        # A failed or cancelled poll must not leave the previous authorization.
        self._writable = frozenset()
        if self._profile == "v13":
            return await self._read_v13()
        if self._blocks:
            blocks = [await self._read(first, count) for first, count in self._blocks]
        else:
            inputs = await self._prefix(_INPUT, 18, 7)
            holding = await self._prefix(_HOLDING, 12, 6)
            # Empty banks and v1.3 images padded at odd offsets are ambiguous.
            if not any((inputs[30002], inputs[30004], inputs[30006], holding[_MODE])):
                raise AcondError("No matching contiguous Acond register map")
            blocks = [inputs, holding]
            if self._profile != "legacy" and len(inputs) == 18 and len(holding) == 12:
                blocks.extend(await self._extensions())
            if self._profile == "extended" and len(blocks) == 2:
                raise AcondError("No extended Acond input map")
            # Cache only successful requests. A timeout anywhere during discovery
            # must leave the entire map open for discovery on the next poll.
            self._blocks = tuple((min(block), len(block)) for block in blocks)

        inputs = {}
        holding = {}
        for block in blocks:
            if min(block) < _HOLDING:
                inputs.update(block)
            else:
                holding.update(block)
        if _has_feedback(inputs, holding):
            self._writable = frozenset(holding)
        return Snapshot(inputs, holding, "extended" if 30021 in inputs else "legacy")

    async def _read(
        self, first: int, count: int, *, probe: bool = False
    ) -> dict[int, int]:
        """Translate to Modbus offsets and check every response, including probes."""
        try:
            if first < _HOLDING:
                words = await self._unit.read_input_registers(first - _INPUT, count)
            else:
                words = await self._unit.read_holding_registers(first - _HOLDING, count)
        except (ModbusError, OSError) as exc:
            if probe and isinstance(
                exc, (IllegalDataAddressError, IllegalDataValueError)
            ):
                return {}
            raise AcondError(f"Cannot read {count} words at {first}: {exc}") from exc
        if (
            not isinstance(words, list)
            or len(words) != count
            or any(type(word) is not int or not 0 <= word <= 0xFFFF for word in words)
        ):
            raise AcondError(f"Invalid response for {count} words at {first}")
        return dict(enumerate(words, first))

    async def _prefix(self, first: int, count: int, minimum: int) -> dict[int, int]:
        """Find the longest readable contiguous prefix on older controllers."""
        if block := await self._read(first, count, probe=True):
            return block
        best = await self._read(first, minimum)
        while count - len(best) > 1:
            middle = (count + len(best)) // 2
            if block := await self._read(first, middle, probe=True):
                best = block
            else:
                count = middle
        return best

    async def _extensions(self) -> list[dict[int, int]]:
        """Probe by generation. Require more than readable EVI padding."""
        # The 8 EVI MH serves zeros through 30020 and 40020. 30021 is the
        # first register that distinguishes it from the 2.34/2.35 map.
        basic = await self._read(30019, 3, probe=True)
        if not basic:
            return []
        # 30022 is a SECMono fault on older models and reserved in 2025.
        driver = await self._read(30023, 2, probe=True)
        if not driver:
            return []
        blocks = [basic, driver]
        cooling = await self._read(40013, 2, probe=True)
        if cooling:
            blocks.append(cooling)

        # xxx.41 and AC781150 add pump controls. AC781180 and AC781207
        # add energy, component status, runtimes and cooling counters.
        pwm = await self._read(30025, 2, probe=True)
        if pwm:
            blocks.append(pwm)
            if cooling and (settings := await self._read(40015, 2, probe=True)):
                blocks.append(settings)
            modern = await self._modern_blocks()
            if modern and self._supported(modern):
                return blocks + modern

        if secmono := await self._read(30022, 1, probe=True):
            blocks.append(secmono)
        return blocks if self._supported(blocks) else []

    def _supported(self, blocks: list[dict[int, int]]) -> bool:
        """Do not promote a bank of padding just because an earlier bank is live."""
        return self._profile == "extended" or any(any(b.values()) for b in blocks)

    async def _modern_blocks(self) -> list[dict[int, int]]:
        """Read 2025 additions without splitting a DINT across requests."""
        energy = await self._read(30027, 15, probe=True)
        if not energy:
            return []
        blocks = [energy]
        for first, count in ((30042, 8), (30050, 19), (30069, 6), (30075, 2)):
            if not (block := await self._read(first, count, probe=True)):
                break
            blocks.append(block)
        if quiet := await self._read(40017, 4, probe=True):
            blocks.append(quiet)
            if reset := await self._read(40021, 1, probe=True):
                blocks.append(reset)
        return blocks

    async def _read_v13(self) -> Snapshot:
        """Normalize the explicit 2018 map's even offsets to common field IDs."""
        inputs: dict[int, int] = {}
        holding: dict[int, int] = {}
        for base, size, target in ((_INPUT, 7, inputs), (_HOLDING, 6, holding)):
            for index in range(size):
                first = base + 2 * index
                target[base + index] = (await self._read(first, 1))[first]
        # Reject the common case of selecting v1.3 on a contiguous controller.
        if not any(inputs.values()) or inputs[30007] & ~0x07 or holding[_MODE] & ~0x3F:
            raise AcondError("Unexpected status or command bits for Acond v1.3")
        return Snapshot(inputs, holding, "v13")

    async def write(self, address: int, value: int) -> None:
        """Write one supported user setting in raw units using FC06.

        Invalid requests raise ValueError before any write. The mode register
        accepts one mode bit only and always uses a fresh read-modify-write.
        """
        if self._profile == "v13":
            raise ValueError("Acond v1.3 is read-only")
        if type(address) is not int or type(value) is not int:
            raise ValueError("Address and value must be integers")
        if address == _MODE:
            if value not in _MODE_BITS.values():
                raise ValueError("Expected exactly one operating mode bit")
        elif limits := _LIMITS.get(address):
            if not limits[0] <= value <= limits[1]:
                raise ValueError(f"Value outside {limits} for register {address}")
        else:
            raise ValueError(f"Unsupported setting {address}")

        async with self._lock:
            if not self._blocks:
                await self._poll()
            if address not in self._writable:
                raise ValueError(f"Register {address} unavailable on this controller")
            if address == _MODE:
                current = (await self._read(_MODE, 1))[_MODE]
                if not _valid_mode(current):
                    raise ValueError("Invalid operating mode feedback")
                value |= current & _STABLE_FLAGS
            elif address == 40008 and (await self._read(30015, 1))[30015] != 2:
                raise ValueError("Manual regulation is required for return temperature")
            try:
                await self._unit.write_register(address - _HOLDING, value)
            except (ModbusError, OSError) as exc:
                raise AcondError(f"Cannot write register {address}: {exc}") from exc

    async def set_mode(self, mode: str) -> None:
        """Select exactly one operating mode without acknowledging a fault."""
        if mode not in _MODE_BITS:
            raise ValueError(f"Unknown Acond mode {mode!r}")
        await self.write(_MODE, _MODE_BITS[mode])
