# Development and quality

This is a standalone HACS integration targeting the [Home Assistant quality scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/). Only Home Assistant can award a Core quality tier.

Use Python 3.14 and an isolated environment. The tests use the Home Assistant test plugin and simulated Modbus units. They do not need a pump.

```sh
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-test.txt
ruff check .
ruff format --check .
mypy
python -m pytest --cov=custom_components.acond --cov-report=term-missing --cov-fail-under=95
```

The protocol package accepts a caller-owned Modbus unit. The config flow acquires a temporary unit. The loaded integration obtains an entry-scoped unit from Home Assistant and polls through a single coordinator. Entities consume snapshots. The protocol owns the register map, optional block discovery, command validation and serialization. Network addresses are redacted from diagnostics.

## Core preparation

- Keep protocol code independent of Home Assistant and extract it to a versioned Python distribution before proposing the Core integration.
- Keep the custom release independently usable. A Core proposal needs a human contributor to review the code, maintain its tests, supply the integration documentation and review every applicable quality-scale rule.
- Check compatibility against the development branch at submission time. Keep public reports precise about tested firmware, read support and physical write verification.
- When adding a controller, include its protocol document revision, a sanitized register fixture and regression tests for missing addresses, signed values and unsupported controls. Do not include credentials or local network details.
