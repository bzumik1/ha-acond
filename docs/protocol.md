# Register profiles and evidence

The controller is the Modbus TCP server. Home Assistant is the client. ACOND input 30001 is FC04 offset 0. Holding 40001 is FC03 offset 0. Setpoints use signed 16-bit tenths of a degree Celsius. The legacy communication status on the controller can indicate a timeout when data exchange stops. Check the controller's MaxCommDataRefresh setting against the 5-second update interval.

## Compatibility

Choose the map printed in the controller documentation. The same controller family can use different maps across firmware releases. If the existing Legacy profile works, keep it. Updating the integration preserves the configured profile, entity IDs and control permission.

| Profile in 0.2.0 | Documented layout or use case | Register coverage | Evidence |
| --- | --- | --- | --- |
| Legacy | 8 EVI MH, CP-1018, application 32.1 | 30001–30018 and 40001–40012 at most | Physical reads and room and hot water target changes through 0.2.0, plus captured data replay |
| v1.3 | 2018 even-offset map | FC04 offsets 0–12 and FC03 offsets 0–10 in steps of two, read-only | Simulation |
| Inputs only | Contiguous base map where holding reads are unwanted | One FC04 read of 30001–30018, no FC03 or commands | Simulation |
| 2.34 / 2.35 | Extended compressor and fault data | Through 30024 and 40014 | Simulation |
| xxx.41 / AC781150 | Includes AC781150_52_v4.3.3.0 | Through 30026 and 40016 | Simulation |
| 2025 | AC781180_52_v4.3.3.24 and AC781207_52_v1.0.3.2 | Through 30076 and 40021, excluding 30022 | Simulation |
| Grandis 2026 | Grandis, Grandis OEM and Grandis UNI revisions below | Through 30079 and 40024, excluding 30022 | Simulation |

The four fixed extended profiles require their documented blocks. They never probe beyond the selected map. A readable register does not prove that the corresponding accessory is installed. There is no model identifier that distinguishes PRO from Aconomis reliably. For these series, check the actual protocol revision and equipment. Controllers offering only HTTP or an incompatible fieldbus are outside scope.

**Automatic detection** checks the contiguous base and probes for extensions during setup. It can encounter an illegal address on older controllers. Use a fixed profile if unsupported reads cause persistent errors. The integration keeps readable measurements when optional counters or command groups are absent. It retries discovery after a transport failure and caches the successful groups for polling. Reload after firmware changes. **Extended** also accepts idle zero-filled extensions, so select it only with documented support. Both discovery modes require additional evidence for SG Ready.

## Hardware evidence

An 8 EVI MH using a CP-1018 returned both base blocks, with live temperatures and an advancing counter. Its own Modbus page lists 30001–30018 and 40001–40012. The next two input words and eight holding words returned zero. Input 30021 and holding 40021 failed with illegal address. Requesting the first 24 inputs together rejected the entire request.

See the [archived ACOND maps from 2018 to 2025](https://github.com/tomcer/ha-extensions/tree/f1a1185a1f445c473ab9d5df0fc3015b56c29f7e/acond/docs) and the [manufacturer catalogue](https://www.acond.cz/ke-stazeni). The 7 April 2026 maps are [Grandis AC781150_52_v4.3.3.25](https://dokumentace.acond.cz/public/AC-Z008-EN.pdf), [Grandis OEM AC781180_52_v4.3.3.25](https://dokumentace.acond.cz/public/AC-Z009-EN.pdf) and [Grandis UNI AC781207_52_v1.0.3.4](https://dokumentace.acond.cz/public/AC-Z010-EN.pdf).

To [report a controller](https://github.com/bzumik1/ha-acond/issues/new?template=compatibility.yml), download diagnostics from the integration menu. Copy only `compatibility`. It includes the selected profile, detected layout, SG support and normalized register keys. For v1.3 these keys represent the common fields after conversion from even offsets. No sensor values or network settings are included in this section. Describe what you compared with the panel. Testing commands is optional.

## Reading and control

| Data | Feedback | Command |
| --- | --- | --- |
| Room one | 30001 target, 30002 current | 40001, 10–30 °C |
| Room two | 30003 target, 30004 current | 40003, 10–30 °C |
| Hot water | 30005 target, 30006 current | 40005, 10–46 °C |
| Operating mode | 30014, status flags at 30007 | 40006, mode bits |
| Heating regulation | 30015 | 40007, AcondTherm, weather compensation or manual |
| Return water | 30008 target, 30009 current | 40008, manual regulation only |

Command echoes and measured feedback can differ. The integration uses input values for display. It never writes during discovery. Explicit control uses single-register FC06 commands. Physical writes have not been verified across controller generations. No PLC reset, injected temperature measurements or fault acknowledgement are exposed.

Register 30007 distinguishes running, fault, hot water heating, circulation, defrost and backup. A running circulation pump alone does not establish compressor activity. On extended maps, 30045 can provide separate component flags. The quiet schedule in 30032–30034 is read-only. Daily energy and instantaneous power are separate measurements. Multiword lifetime totals and runtime counters stay in raw diagnostics because word order and the overlapping minute fields need confirmation. Condensing and evaporating readings are temperatures in °C. These maps do not document pressure readings.

### Compressor and grid diagnostics

- With both 30020 and 30024, **Configure** offers raw diagnostics by default, PRO output in watts, or speed in rpm. Select units only after checking the manual. A reading of 5000 is plausible for either unit. Each interpretation uses distinct entity IDs so histories cannot mix. The limit has no measurement statistics. Code 30044 describes thermal capacity. Driver codes remain numeric because fault tables differ.
- The 2026 map adds SG1, SG2 and SG control via Modbus in bits 13–15 of 30007. The three other disabled diagnostics are the SG type (30077), limit in tenths of a kW (30078) and percentage limit (30079). Types 0–3 mean legacy, zero consumption, a kW limit and a percentage limit. These limits are settings, separate from actual power.
- Discovery requires readable endpoints 30076 and 40021 and two complete, plausible SG groups at 30077–30079 and 40022–40024. If both groups read entirely zero, only the fixed 2026 profile enables SG interpretation. Older maps continue to reject high bits for control. A mode change preserves current SG flags on confirmed hardware by rereading 40006 immediately before the write. It clears the acknowledgement bit and never sets an SG limit. No HA command writes registers 40022–40024.

## Confirming commands

Version 0.1.3 checks every command from Home Assistant against the effective input listed above. Room targets have used this check since 0.1.2. The integration sends a single FC06 write, reads the controller immediately and, if necessary, reads again after waits of 0.5 and 1.5 seconds. The waits exclude transfer time. Other HA commands for this pump wait until the check finishes. Normal polling continues.

For example, the heat pump mode command uses bit value 2 in 40006, while its effective code in 30014 is 1. For domestic hot water, confirmation compares the requested temperature with 30005. The tank temperature at 30006 can take much longer to change.

A failed refresh, a stale snapshot or a persistent mismatch raises an error. A timeout leaves the outcome uncertain. Check the panel before sending another command. The integration never repeats or reverses the write automatically. An already matching value confirms the resulting state only. It cannot prove the controller processed a new command.

## Room setpoint test

The thermostat displays the controller's effective target. A successful Modbus response alone cannot establish that the controller applied a change. From 0.1.2, Home Assistant checks the effective target after each room command and reports an error if it cannot confirm the request. It only repeats reads. A later change by a schedule or wall controller remains possible.

1. Check that the pump shows **ModbusTCP O.K.** and note **MaxCommDataRefresh** if the controller exposes these settings. Use only one Modbus client. Check schedules and automations that control the same circuit.
2. Record the original target on the panel. Change it slightly on the panel and check the target in HA after a polling interval. Restore the original and wait for both to agree.
3. If safe for your installation, change the target once in HA by 0.5 °C. Compare the panel with HA and download diagnostics from **Settings → Devices & services → ACOND** after an update. Diagnostics describe the most recent poll, not a history of commands.
4. Restore the original target and check both displays. If HA cannot restore it, use the wall controller. Avoid repeated write automations.
5. In diagnostics compare the following raw values. Divide each by ten for °C. Do not write to the measured temperature registers. They can override the room sensor.

| Circuit | Command in holding registers | Effective target in inputs | Measured temperature in inputs |
| --- | --- | --- | --- |
| 1 | 40001 | 30001 | 30002 |
| 2 | 40003 | 30003 | 30004 |

If only the holding value changes, the controller has yet to confirm the new target. If both values stay at the original target, the command did not persist through the readback. Neither result identifies the cause. If both change and later revert, record when the reversal occurs and check other control sources.

### Field observations

ACOND 8 EVI MH, Tecomat Foxtrot CP-1018, web display version 32.1, AcondTherm, circuit 1, unit 1. The physical thermostat changed the target visible in HA. In the opposite direction FC06 acknowledged 240 (24.0 °C) at offset 0. Both 30001 and 40001 returned 235 (23.5 °C) about 0.1 seconds after acknowledgement and again after 12 seconds. This occurred during defrost and normal heating. The original target was restored and verified. With Home Assistant stopped, an independent FC16 test targeted only 40001 with a quantity of one. The client reported `Device response does not match request`. Both registers still read 235. This does not establish that the controller rejects all FC16 requests.

FC06 writes a single register and echoes its address and value. FC16 (hex 0x10) writes a contiguous block and confirms its starting address and register count. Neither response confirms the effective room target. The integration uses FC06 only. In a live test of 0.1.2 it read the target immediately, then after waits of 0.5 and 1.5 seconds, and reported the unconfirmed change. A separate command restoring 23.5 °C passed verification. These observations apply to one installation.

When contacting support, include the model, application version, regulation mode, circuit, function code if known, and the two readings before and after the command. Ask whether this firmware accepts room setpoints with the installed wall controller and whether external control requires a separate setting. Remove addresses, device identifiers and personal information before sharing logs.

### Communication timeout and room control

The [ACOND communication instructions](https://github.com/tomcer/ha-extensions/blob/master/acond/docs/Acond_ModbusTCP%20v2.35%20-%20ENG.pdf) describe a fallback to local values when the communication timer expires. The timer affects the entire controller. Check the installer’s requirements for external sensor inputs before changing it.

On the controller open **ModbusTCP** from the main page. Check **Start komunikace**, **Server ID**, **MaxCommDataRefresh** (minutes and seconds), the status and the error field. The heartbeat at 30017 is a running counter. Its movement alone does not confirm that the controller refreshes its communication timer.

| Condition on this installation | Result |
| --- | --- |
| Start enabled, ID 1, interval 00:00, ModbusTCP false | Live reads worked. The controller echoed FC06 but retained 235. |
| Interval changed to 00:30, status O.K. | HA sent 240 once via FC06. The web monitor showed 240 in both 40001 and 30001 and HA displayed 24.0 °C for the 12-second observation. Restoring 235 via HA succeeded. |
| After the interval elapsed | Status returned to false despite polling every five seconds. A new 240 request failed verification and both values remained 235. |
| Legacy profile, communication switched off and back on, HA entry reloaded | The controller still showed ILLEGAL DATA ADDRESS and false. HA received valid FC04 and FC03 responses for the base blocks. A room command did not take effect. |
| HA stopped, one client, one word per request, three seconds apart | All 13 reads of 30001, 30017 and 40001 succeeded over 37 seconds. Heartbeat advanced from 98 to 125. Status remained false with the same exception. No Modbus writes were issued during this test. The timer was restored to 00:00 afterward. |

For a confirmed 18-input, 12-holding map select **Legacy** to avoid probing unsupported extensions at setup. Automatic detection requests 30019–30021, which this controller rejects. The controller still displayed the exception after subsequent valid reads. Its origin and connection to the timer remain unconfirmed. Do not treat 00:30 as a universal fix, continually reset the timer, inject room sensor values or write to another unit ID.

Version correction: the running controller displayed 32.1 on its main and Modbus pages. The previous 31.9 attribution was unverified. The test relied on FC06 for the setpoint, without web-based temperature writes.

### Does 00:00 make a command permanent?

It did not on the tested unit. Page 1 of the [ACOND protocol dated 7 April 2026](https://dokumentace.acond.cz/public/AC-Z008-CZ.pdf) describes MaxCommDataRefresh as an interval without data being received or sent. It assigns no special meaning to a zero interval. The 00:00 examples in the quiet-mode schedule concern times of day. The document covers a different software revision, so zero handling cannot be generalized.

Check FC06 acknowledgement, effective target 30001 and retention beyond the communication interval separately. A short-lived target change does not establish retention. Persistence across a restart or client disconnection was not tested. Repeated setpoint writes could override manual changes at the thermostat.

### Follow-up tests with an existing communication error

- [Another EVI installation](https://github.com/tomcer/ha-extensions/blob/2650981d7ba52fe8570b8a2ac15ca6ebe2254f69/acond/modbus_acond.yaml) associated the address error with FC03 reads. With HA stopped, a single client used only FC04. All 17 reads of 30001–30018 succeeded roughly four seconds apart over 65 seconds. We observed the controller for longer than 30 seconds with the interval set to 00:30. This time we saw no O.K. indication. Omitting FC03 did not clear the existing condition. The test does not identify what triggered it.
- Temporarily assigning unit 3 to both the controller and HA produced valid FC04 and FC03 responses from unit 3. Status remained false beyond 30 seconds with the interval set to 00:30. We do not recommend changing the unit ID as a fix. Unit 2 is reserved for cascades.
- Both follow-up tests used read-only Modbus requests. We verified unit 1, interval 00:00, Legacy profile, HA controls enabled and a target of 23.5 °C after restoration.

If false and ILLEGAL DATA ADDRESS persist alongside valid replies, ask the installer which event refreshes the timer in your application version and how command processing resumes after an address exception.

### What persisted after timeout on version 32.1

Two unanswered queries and a stopped heartbeat confirmed a communication interruption. Reads resumed when communication was re-enabled, but the web page still displayed ILLEGAL DATA ADDRESS. The following times are approximate, measured from the timer change. HA polled the base blocks every five seconds.

| Elapsed | Observation |
| --- | --- |
| 0 s | Increasing the interval from 00:30 to 01:00 produced status O.K. |
| 21 s | A single FC06 changed 40001 from 235 to 240. The controller also reported 240 in 30001. |
| 59–62 s | Status changed to false. Both registers still showed 240. |
| 85 s | An FC06 request to restore 235 failed verification. Both registers remained at 240. |
| After increasing to 01:30 | Status returned to O.K. and a new FC06 restored 235 in both registers. |

**The accepted target persisted during false. The next change failed.** The status transition tracked the timer setting despite a successful target change in the meantime. Increasing the limit is not a lasting solution. The web page showed the same exception in both states. Its role in timer refresh is unknown.

[A separate 8 EVI MH running version 32.0](https://support.tecomat.cz/dotaz/modbustcp-bit-c4-adresy-30007-tc-status-nemeni-se) shows 00:10 in a screenshot. On this 32.1 installation at 00:10, all 21 FC04 reads succeeded roughly two seconds apart over 42 seconds. The sole client made no holding register reads. Status stayed false, including after a single FC16 with the existing target of 235. We restored 00:00 and verified 23.5 °C.

#### FC16 response mismatch

| Hex PDU | Meaning |
| --- | --- |
| `10 00 00 00 01 02 00 EB` | Request for one register starting at offset 0, value 235 |
| `10 00 00 00 01` | Expected confirmation |
| `10 02 00 00 01` | Received confirmation reporting offset 512 |

The transaction ID, unit, function and quantity matched. [Modbus specification section 6.12](https://www.modbus.org/file/secure/modbusprotocolspecification.pdf) requires the same starting address. The response provides no evidence of a write to offset 512 and no reason to try that address. This is distinct from exception 02 on the web display. The integration uses only FC06 for setpoint writes.

[TECO TXV 003 52.01, pp. 33–35 and 42–44](https://www.tecomat.cz/uploads/files/DOCS/cze/TXV00352_01.pdf#page=33) distinguishes connection state, reads, writes, message counts and exception counts. Ask support which signal refreshes the timer in application 32.1 and whether successful exchanges resume refreshing it after an address error.

### Testing 04:30 on the 8 EVI MH

[A community guide for other ACOND series](https://github.com/pavorlechre/homeassistant-acond/blob/853ff535959456fe4f5b40a5d5ece7d6df0911f0/README.md#L84-L86) recommends at least four minutes and thirty seconds for connection stability. This 32.1 EVI stayed connected but stopped applying new room commands after 270 seconds.

| Time after setting 04:30 | Controller state and result |
| --- | --- |
| 33–48 s | HA changed the target from 23.5 to 24.0 °C and back. Both 40001 and 30001 confirmed each change. |
| 220–230 s | Heartbeat 30017 wrapped from 252 to 7 while status stayed O.K. |
| 269 s / 271 s | The first sample showed O.K., the second false. Valid FC04 and FC03 responses continued five seconds apart across the transition. |
| 289–295 s | FC06 acknowledged a new request for 24 °C. Both registers remained at 23.5 °C and HA reported the unconfirmed target. |

The web page displayed ILLEGAL DATA ADDRESS throughout. The capture across the transition contained no Modbus exception. Neither the accepted setpoint writes nor regular reads extended the observed interval. We restored the original 00:00 after verification. Increasing the timeout is not a lasting fix.

### Longer intervals on version 32.1

The MaxCommDataRefresh field allowed typing `99:59`, but submitting it left the previous setting unchanged. We verified this starting from both `00:00` and `00:30`. The controller accepted `59:59` and displayed it after reopening the page. This is the longest value we verified. The exact upper bound remains unknown. Within the first minute, both registers confirmed the change from HA to 24 °C and the return to 23.5 °C.

The trial started at 14:20:04 CET on 30 December 2026. At 14:26:41 HA again changed the room target from 23.5 to 23.6 °C and restored 23.5 °C at 14:26:47. The climate entity and target sensor confirmed both steps. All five subsequent checks were read-only. The pump was heating with the room at 23.6 °C at 14:36 and 15:16. It was heating domestic hot water at 14:47, 14:56 and 15:06. We skipped writes in these conditions as a precaution. We tested a room target write during domestic hot water heating the next day.

The nominal expiry was 15:20:03. At 15:21:57 the panel still showed `59:59` and reported `ModbusTCP false` and `Exception: ILLEGAL DATA ADDRESS`. Registers 40001 and 30001 both showed 235 (23.5 °C). HA had fresh readings and reported no pump fault. The pump was still heating with the room at 23.6 °C, so we skipped the final write. This trial established neither the exact transition time nor whether a write after expiry would succeed. We restored the original `00:00` and verified it by reopening the page. The room target remained at 23.5 °C.

At 15:31:40, after restoring `00:00`, we requested a decrease from 23.5 to 23.4 °C via `climate.set_temperature` while the pump was idle. HA reported an unconfirmed write. At 6 and 12 seconds after the error, both the climate target and the target sensor still read 23.5 °C. The sensor’s last change timestamp was unchanged. This test covers `00:00` only. It leaves write behavior with an expired `59:59` setting unverified.

### Write with heating off after SD card replacement

On 31 December 2026 at 13:47 CET, with HA in `off` mode and AcondTherm selected, `climate.set_temperature` succeeded for 23.5 → 23.4 → 23.5 °C. Six seconds after each write, the climate target and feedback from register 30001 both matched the requested value. The mode stayed off and the pump reported no fault. About eight minutes earlier the panel showed `00:00`, `ModbusTCP false` and `No error`. We did not sample the panel during the writes. This test does not establish why the behavior changed or whether writes work in heat mode.

### Write during active heating

On 31 December 2026 at 15:08 CET we used `select.select_option` to change the operating mode from `off` to `heat_pump`. HA confirmed power, pump operation and the `heating` action. With the room at 22.8 °C, we used `climate.set_temperature` to change the target from 23.5 to 23.6 °C and then back to 23.5 °C. Six seconds after each write, the climate target and register 30001 matched the requested value. The pump was heating without a reported fault at both checks. AcondTherm remained selected. Success in both modes does not explain the earlier failures.

### Version 0.1.3 during domestic hot water heating

On 31 December 2026 at 16:16 CET, we tested an 8 EVI MH with the Legacy profile on HA Core 2026.12.4. We changed the domestic hot water target from 45.0 to 45.1 °C and back, then the room target from 23.5 to 23.6 °C and back. Six seconds after each write, the entity target matched the effective feedback. Domestic hot water heating stayed active and the pump reported no fault.

We selected the existing heat pump mode and AcondTherm regulation again and verified codes 1 and 0 in inputs 30014 and 30015. For this release we tested transitions between modes, the second circuit, manual return and rejected commands in simulation only.

### Version 0.2.0 on the 8 EVI MH

On 31 December 2026 we upgraded from 0.1.3 on HA Core 2026.12.4. After the HA restart, the Legacy profile and opt-in controls remained in place. All 36 registered entities retained their IDs and 24 remained enabled. The climate action tracked a defrost cycle and returned to heating.

During space heating, we used HA to change the room target from 23.5 to 23.6 °C and back, followed by the hot water target from 45.0 to 44.9 °C and back. Six seconds after each of the four writes, the entity target and effective feedback at 30001 or 30005 agreed. Heating continued without a reported fault. We checked heat pump mode and AcondTherm regulation by reading their current values. Manual return control was unavailable as expected under AcondTherm. We tested mode and regulation changes, the second circuit and manual return control in simulation only for this release.
