# ACOND

[![Validate](https://github.com/bzumik1/ha-acond/actions/workflows/validate.yml/badge.svg)](https://github.com/bzumik1/ha-acond/actions/workflows/validate.yml)
[Český návod](docs/cs.md) · [Register profiles](docs/protocol.md) · [Related projects](docs/related.md) · [Development](docs/development.md)

Monitor an ACOND heat pump locally in Home Assistant. See room, domestic hot water and heating water temperatures, follow defrost cycles, and distinguish a heat demand from a running circulation pump. Enable controls separately if you want to change setpoints.

This is an independent community integration. It uses Home Assistant's shared Modbus connection API. No cloud account, separate Modbus YAML or web credentials are needed.

## Before installation

- Use Home Assistant Core **2026.12.3 or later** and a controller with **Modbus TCP enabled**. Ask your installer if the setting is unavailable. Web access alone is insufficient.
- Confirm the host, TCP port (usually 502) and Modbus unit ID (usually 1). Reserve the controller's address in DHCP. Keep Modbus on a trusted local network.
- Stop other Modbus clients for this pump, including older YAML configurations. Some controllers accept only one master. A YAML hub and the shared integration API can open separate connections.
- Check for another custom integration using the folder `custom_components/acond`. Back up your configuration and migrate deliberately. Two integrations with this domain cannot coexist. Check any old automations that write registers.

## Install

[Open the repository in HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=bzumik1&repository=ha-acond&category=integration) or open **HACS → Custom repositories**. Add `https://github.com/bzumik1/ha-acond` as an **Integration** and download **ACOND**.

For manual installation, copy the complete [acond folder](custom_components/acond) from a [release](https://github.com/bzumik1/ha-acond/releases) to `/config/custom_components/acond`. The manifest must be directly inside that folder.

1. Restart Home Assistant.
2. Open **Settings → Devices & services → Add integration → ACOND**.
3. Enter the host without a URL scheme, port and unit ID. Choose **Legacy** for an 8 EVI MH. If you know the protocol revision, choose its [fixed profile](docs/protocol.md#compatibility). **Automatic detection** tries additional addresses on contiguous maps. Select **v1.3** manually for the 2018 even-offset map.
4. Compare the room and water temperatures with the pump display. Enable optional sensors only for installed equipment.

Use **Reconfigure** to update the endpoint or profile. Enable controls in **Configure** only after checking readings. An endpoint change requires a fresh opt-in. The integration polls every 5 seconds and checks the effective setting after each command. If the controller does not confirm the value, Home Assistant reports an error. Check the panel before trying again. [How confirmation works](docs/protocol.md#confirming-commands).

## What appears

| Feature | Availability |
| --- | --- |
| Room and water temperatures, targets, outdoor air, operating status | Basic map, depending on the registers returned |
| Second circuit, pool, solar and brine readings | Optional, disabled by default where applicable |
| Fault codes, pump speed, instantaneous power, COP, daily energy, refrigerant temperatures | Extended maps only, subject to controller support |
| Output in watts on PRO or compressor speed in rpm | Select the documented units in **Configure** when both compressor registers are present |
| SG Ready inputs, mode and power limits | Grandis 2026 map, six optional read-only diagnostics |
| Room thermostats, domestic hot water target, operating mode, regulation and manual return target | Opt-in on compatible maps. Manual return target requires manual regulation |

The 8 EVI MH is the hardware reference. Newer protocol layouts are tested with simulated devices. Model names alone cannot determine firmware capabilities. See the [compatibility table and test evidence](docs/protocol.md#compatibility). The fixed extended profiles, FC04-only option, compressor units and SG Ready diagnostics require version 0.2.0 or later.

### Example automation

Use a **State** trigger in the automation editor to notify a phone if the fault sensor stays on for two minutes. Choose the actual entity from your device. This example creates a local notification.

```yaml
alias: Acond fault notification
triggers:
  - trigger: state
    entity_id: binary_sensor.acond_fault
    to: "on"
    for: "00:02:00"
actions:
  - action: persistent_notification.create
    data:
      title: Acond
      message: Check the fault shown on the heat pump controller.
```

The integration adds no custom actions, triggers or conditions. Use standard Home Assistant entities and actions. Changing operating mode can stop heating. Verify the effect on the controller before automating it.

## Troubleshooting and removal

- **Cannot connect** — verify the unit ID and Modbus activation. Close other clients and give the controller time to release the previous connection.
- **Unavailable** — Home Assistant retries failed reads. Check network connectivity, then reload the entry. A controller can report a communication timeout when polling stops.
- **Missing entities** — inspect disabled entities, check the selected profile and reload after firmware updates. A readable zero does not establish that an accessory exists.
- **No controls** — check the options, profile and regulation type. A read-only profile cannot be unlocked with the option.
- **Room target returns to its old value** — check the [room setpoint test](docs/protocol.md#room-setpoint-test). On an 8 EVI MH check **ModbusTCP O.K.** and **MaxCommDataRefresh** on the controller. Live sensor values alone do not prove that the controller is accepting room commands.
- **Report a problem** — download diagnostics from the integration menu. For a [compatibility report](https://github.com/bzumik1/ha-acond/issues/new?template=compatibility.yml), share only the `compatibility` section with the model and firmware. The full file contains readings and settings.

To remove, first disable automations that target the pump. Delete the entry in **Settings → Devices & services**, then remove the download in HACS or the manually installed folder and restart. Removal does not restore previously changed pump settings.

Licensed under [Apache 2.0](LICENSE).
