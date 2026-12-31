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

# Fixed layouts avoid requests past the last documented word on controllers
# that latch an error after an unsupported read. Keep multiword values together.
_BASE: Final = ((30001, 18), (40001, 12))
_V234: Final = ((30019, 6), (40013, 2))
# 30022 is reserved in the modern layouts.
_V2025: Final = (
    (30019, 3),
    (30023, 4),
    (30027, 15),
    (30042, 8),
    (30050, 19),
    (30069, 8),
    (40013, 9),
)
_SG_BLOCKS: Final = ((30077, 3), (40022, 3))
_FIXED: Final = {
    "v234": _V234,
    "v41": (*_V234, (30025, 2), (40015, 2)),
    "v2025": _V2025,
    "v2026": (*_V2025, *_SG_BLOCKS),
}
READ_ONLY_PROFILES: Final = ("v13", "inputs_only")
PROFILES: Final = ("auto", "legacy", "extended", *_FIXED, *READ_ONLY_PROFILES)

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
_SG_FLAGS: Final = 0xE000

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


def _valid_sg(inputs: dict[int, int], holding: dict[int, int]) -> bool:
    """Check both complete SG Ready banks against AC-Z008/009/010."""
    return all(
        0 <= bank.get(first + offset, -1) <= maximum
        for bank, (first, _) in zip((inputs, holding), _SG_BLOCKS, strict=True)
        for offset, maximum in enumerate((3, 1000, 100))
    )


def _stable_flags(sg_ready: bool) -> int:
    return _STABLE_FLAGS | (_SG_FLAGS if sg_ready else 0)


def _valid_mode(word: int, sg_ready: bool) -> bool:
    """Require one active mode and no undocumented bits in TC_set."""
    return word & _MODE_MASK in _MODE_BITS.values() and not word & ~(
        _MODE_MASK | _ACK | _stable_flags(sg_ready)
    )


def _has_feedback(data: Snapshot) -> bool:
    """Authorize controls only on a plausible, contiguous controller image.

    The short maps lack mode or regulation feedback. On padded v1.3 devices
    the odd offsets (actual temperatures and TC_set) can all read as zero.
    Neither layout is safe to address as a writable modern controller.
    """
    inputs, holding = data.inputs, data.holding
    return (
        _valid_mode(holding[_MODE], data.sg_ready)
        and holding.get(40007) in (0, 1, 2)
        and inputs.get(30014) in (0, 1, 3, 4, 5, 6)
        and inputs.get(30015) in (0, 1, 2)
        and data.status is not None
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

    @property
    def sg_ready(self) -> bool:
        """Both SG banks are always discovered and validated together."""
        return 30077 in self.inputs and 40022 in self.holding

    @property
    def status(self) -> int | None:
        """High bits are SG signals only on confirmed 2026 maps."""
        word = self.inputs.get(30007)
        limit = 0xFFFF if self.sg_ready else 0x2000
        return word if word is not None and 0 <= word < limit else None


class AcondDevice:
    """Use a caller-owned Modbus unit for all exchanges with one heat pump.

    Auto discovers the supported blocks on the first successful read. Legacy
    limits polling to the EVI map. Extended requires the 2.34 input map
    and also accepts all-zero extensions. The 2018 v1.3 map requires
    explicit selection and is read-only. Recreate after a firmware change.
    """

    def __init__(self, unit: ModbusUnit, profile: str = "auto") -> None:
        if profile not in PROFILES:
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
        if self._profile == "inputs_only":
            # Never touch FC03 or probe extensions on FC04-only installations.
            inputs = await self._read(_INPUT, 18)
            if not any((inputs[30002], inputs[30004], inputs[30006])):
                raise AcondError("No matching contiguous Acond input map")
            return Snapshot(inputs, {}, "inputs_only")
        if self._blocks:
            blocks = [await self._read(first, count) for first, count in self._blocks]
        else:
            blocks = await self._discover()

        inputs = {}
        holding = {}
        for block in blocks:
            if min(block) < _HOLDING:
                inputs.update(block)
            else:
                holding.update(block)
        data = Snapshot(inputs, holding, "extended" if 30021 in inputs else "legacy")
        if data.sg_ready and not _valid_sg(inputs, holding):
            raise AcondError("Invalid SG Ready register values")
        if not self._blocks:
            self._blocks = tuple((min(block), len(block)) for block in blocks)
        if _has_feedback(data):
            self._writable = frozenset(holding)
        return data

    async def _discover(self) -> list[dict[int, int]]:
        """Validate the base map before requesting any extended addresses."""
        fixed = _FIXED.get(self._profile)
        if fixed:
            inputs, holding = [await self._read(first, count) for first, count in _BASE]
        else:
            inputs = await self._prefix(_INPUT, 18, 7)
            holding = await self._prefix(_HOLDING, 12, 6)
        if not any((inputs[30002], inputs[30004], inputs[30006], holding[_MODE])):
            raise AcondError("No matching contiguous Acond register map")

        blocks = [inputs, holding]
        if fixed:
            blocks.extend([await self._read(first, count) for first, count in fixed])
        elif self._profile != "legacy" and len(inputs) == 18:
            blocks.extend(await self._extensions(len(holding) == 12))
        if self._profile == "extended" and len(blocks) == 2:
            raise AcondError("No extended Acond input map")
        return blocks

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

    async def _extensions(self, full_holding: bool) -> list[dict[int, int]]:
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
        cooling = full_holding and await self._read(40013, 2, probe=True)
        if cooling:
            blocks.append(cooling)

        # xxx.41 and AC781150 add pump controls. AC781180 and AC781207
        # add energy, component status, runtimes and cooling counters.
        pwm = await self._read(30025, 2, probe=True)
        if pwm:
            blocks.append(pwm)
            settings = cooling and await self._read(40015, 2, probe=True)
            if settings:
                blocks.append(settings)
            modern = await self._modern_blocks(bool(settings))
            if modern:
                # A readable modern bank makes 30022 ambiguous even when idle.
                if self._supported(modern):
                    return blocks + modern
                return blocks if self._supported(blocks) else []

        if secmono := await self._read(30022, 1, probe=True):
            blocks.append(secmono)
        return blocks if self._supported(blocks) else []

    def _supported(self, blocks: list[dict[int, int]]) -> bool:
        """Do not promote a bank of padding just because an earlier bank is live."""
        return self._profile == "extended" or any(any(b.values()) for b in blocks)

    async def _optional_group(self, first: int, *sizes: int) -> list[dict[int, int]]:
        """Prefer a single read. Split only at documented field boundaries."""
        if whole := await self._read(first, sum(sizes), probe=True):
            return [whole]
        parts = []
        for size in sizes:
            if part := await self._read(first, size, probe=True):
                parts.append(part)
            first += size
        return parts

    async def _modern_blocks(self, full_holding: bool) -> list[dict[int, int]]:
        """Keep independent measurements if a controller omits optional counters."""
        if energy := await self._read(30027, 15, probe=True):
            blocks = [energy]
        else:
            blocks = await self._optional_group(30027, 1, 1, 1)
            if not blocks:
                return []
            for first, count in ((30030, 2), (30032, 3), (30035, 4)):
                if block := await self._read(first, count, probe=True):
                    blocks.append(block)
            blocks.extend(await self._optional_group(30039, 2, 1))
        blocks.extend(await self._optional_group(30042, 3, 3, 2))
        if runtimes := await self._read(30050, 19, probe=True):
            blocks.append(runtimes)
        blocks.extend(await self._optional_group(30069, 4, 2))
        if counter := await self._read(30075, 2, probe=True):
            blocks.append(counter)
        if full_holding and (quiet := await self._read(40017, 4, probe=True)):
            blocks.append(quiet)
            if reset := await self._read(40021, 1, probe=True):
                blocks.append(reset)
                if any(30076 in block for block in blocks):
                    blocks.extend(await self._sg_blocks())
        return blocks

    async def _sg_blocks(self) -> list[dict[int, int]]:
        """Never infer SG from high bits or zero-filled padding alone."""
        inputs = await self._read(*_SG_BLOCKS[0], probe=True)
        if not inputs:
            return []
        holding = await self._read(*_SG_BLOCKS[1], probe=True)
        if _valid_sg(inputs, holding) and (
            any(inputs.values()) or any(holding.values())
        ):
            return [inputs, holding]
        return []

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
        if self._profile in READ_ONLY_PROFILES:
            raise ValueError("This Acond profile is read-only")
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
                sg_ready = 40022 in self._writable
                if not _valid_mode(current, sg_ready):
                    raise ValueError("Invalid operating mode feedback")
                value |= current & _stable_flags(sg_ready)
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
