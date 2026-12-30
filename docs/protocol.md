# Register profiles and evidence

The controller is the Modbus TCP server. Home Assistant is the client. ACOND input 30001 is FC04 offset 0. Holding 40001 is FC03 offset 0. Setpoints use signed 16-bit tenths of a degree Celsius. The legacy communication status on the controller can indicate a timeout when data exchange stops. Check the controller's MaxCommDataRefresh setting against the 15-second update interval.

| Profile | Selection and limitations |
| --- | --- |
| Auto | Detects contiguous layouts at setup. Uses readable register groups and rejects empty extensions. Reload after a firmware or capability change. |
| Legacy | Limits polling to the base map. The 8 EVI MH requires two reads per update, 18 input words and 12 holding words. |
| Extended | For documented newer controllers whose optional blocks can be all zero when idle. Unsupported addresses still limit discovery. A successful read alone cannot prove that hardware is fitted. |
| v1.3 | Explicit read-only profile for the even-offset 2018 map. No controls. Check the controller protocol revision before selecting it. |

## Hardware evidence

An 8 EVI MH using a CP-1018 and application software 31.9 returned both base blocks, with live temperatures and an advancing counter. Its own Modbus page lists 30001–30018 and 40001–40012. The next two input words and eight holding words returned zero. Input 30021 and holding 40021 failed with illegal address. Requesting the first 24 inputs together rejected the entire request.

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
