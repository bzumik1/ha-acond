# Register profiles and evidence

The controller is the Modbus TCP server. Home Assistant is the client. ACOND input 30001 is FC04 offset 0. Holding 40001 is FC03 offset 0. Setpoints use signed 16-bit tenths of a degree Celsius. The legacy communication status on the controller can indicate a timeout when data exchange stops. Check the controller's MaxCommDataRefresh setting against the 5-second update interval.

| Profile | Selection and limitations |
| --- | --- |
| Auto | Detects contiguous layouts at setup. Uses readable register groups and rejects empty extensions. Reload after a firmware or capability change. |
| Legacy | Limits polling to the base map. The 8 EVI MH requires two reads per update, 18 input words and 12 holding words. |
| Extended | For documented newer controllers whose optional blocks can be all zero when idle. Unsupported addresses still limit discovery. A successful read alone cannot prove that hardware is fitted. |
| v1.3 | Explicit read-only profile for the even-offset 2018 map. No controls. Check the controller protocol revision before selecting it. |

## Hardware evidence

An 8 EVI MH using a CP-1018 returned both base blocks, with live temperatures and an advancing counter. Its own Modbus page lists 30001–30018 and 40001–40012. The next two input words and eight holding words returned zero. Input 30021 and holding 40021 failed with illegal address. Requesting the first 24 inputs together rejected the entire request.

The extended layouts follow ACOND documents 2.34, 2.35, xxx.41, AC781150, AC781180 and AC781207, available in the [protocol archive](https://github.com/tomcer/ha-extensions/tree/master/acond/docs). They are covered by simulated responses. There is no guarantee that every Grandis, Economis, PRO or earlier controller implements a specific map. A controller exposing only HTTP or an incompatible fieldbus is outside this integration's scope.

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

Register 30007 distinguishes running, fault, hot water heating, circulation, defrost and backup. A running circulation pump alone does not establish compressor activity. On extended maps, 30045 can provide separate component flags. Registers 30020 and 30024 have model-dependent units and are raw diagnostics. Multiword lifetime counters are omitted until the word order is verified. Daily energy registers and instantaneous readings are separate measurements.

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
