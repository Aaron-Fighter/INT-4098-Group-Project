# StepMate AIM Firmware

The receiving-area controller runs on a **NodeMCU 1.0 (ESP-12E Module)**. It samples an active-LOW infrared sensor, reports a debounced presence state to the desktop application, and drives the reward servo when the application sends a reward command.

- [Hardware wiring, detection logic, serial protocol, and servo behavior](receiving_zone_ir/README.md)
- [Arduino sketch](receiving_zone_ir/receiving_zone_ir.ino)
- [Full product setup](../README.md)

Use the `receiving_zone_ir` sketch for the current build. Scoring is performed by the desktop application; the firmware reports sensor state and operates the gate.
