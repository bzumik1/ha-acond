# Why another ACOND integration?

An 8 EVI MH controller accepted reads of 18 input and 12 holding registers. A request for 24 input registers failed as a whole with Modbus exception 02. Ten additional words were readable as zeros even though the controller's own status page did not describe them.

We wanted Home Assistant to own the TCP connection, an initial read-only setup, and register discovery that would handle these differences. We also wanted to configure a device in the UI and avoid manually maintaining sensor addresses. These requirements led to an independent implementation using the same Home Assistant APIs as [WAFE](https://github.com/bzumik1/ha-wafe).

## Projects considered

These links acknowledge other approaches. Their capabilities may change over time.

| Project | Approach |
| --- | --- |
| [JH-Soft-Technology/acond-heatpump-ha](https://github.com/JH-Soft-Technology/acond-heatpump-ha) | Asynchronous TCP client, compact reads, dashboard and [legacy YAML](https://github.com/JH-Soft-Technology/acond-heatpump-ha/blob/main/legacy/packages/acond.yaml) |
| [wojtech-kovac08/ha-acond](https://github.com/wojtech-kovac08/ha-acond) | PyModbus and independent register blocks |
| [pavorlechre/homeassistant-acond](https://github.com/pavorlechre/homeassistant-acond) | Grandis, Economis and PRO features using PyModbus |
| [jiribires/acond-heat-pump-ha](https://github.com/jiribires/acond-heat-pump-ha) | Separate [Python library](https://github.com/jiribires/acond-heat-pump) with a 24-word read in version 1.3.0 |
| [tomcer/ha-extensions](https://github.com/tomcer/ha-extensions/tree/master/acond) | YAML, web data, automations and a useful archive of protocol documents |
| [MaGiCaLB/acond_grandis_r](https://github.com/MaGiCaLB/acond_grandis_r) | Grandis R using Home Assistant Modbus YAML |
| [piotrekcrash/acond_pro_heat_pump](https://github.com/piotrekcrash/acond_pro_heat_pump), [AmazingDreams/acond-ha](https://github.com/AmazingDreams/acond-ha), [maurcabezas/acond-integration-ha](https://github.com/maurcabezas/acond-integration-ha) | Web interface clients |

Also reviewed the forks by [rattkin](https://github.com/rattkin/homeassistant-acond), [pszczolek90](https://github.com/pszczolek90/homeassistant-acond) and [gansb](https://github.com/gansb/acond-heatpump-ha). Related tools include [Acond Regulator](https://github.com/pavorlechre/acond_regulator), the [Lovelace card](https://github.com/epcim/acond-heat-card) and the [iOS app](https://github.com/TheBoldApps/acond-heating). These are separate projects. Compatibility with their entity names or commands is not assumed.
