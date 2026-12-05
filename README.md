# penplotter

Control software and bring-up docs for a home-built A5 pen plotter (rev 2): Arduino Uno + CNC shield running stock GRBL 1.1h, controlled over USB (laptop now, Raspberry Pi 4 later).

| Path | What it is |
|---|---|
| `docs/software.md` | **A5 Plotter desktop app: install, updates, use, safety rules, releasing** |
| `plotter/` | The control software (app window + GRBL streamer + SVG to G-code). Start: `python -m plotter.desktop --sim` |
| `packaging/`, `.github/workflows/` | Windows installer build and automatic GitHub Releases |
| `tests/` | pytest suite, runs against the built-in GRBL simulator only |
| `test_files/` | Calibration square, first-plot star, letter F orientation test |
| `docs/commissioning.md` | Step-by-step electronics bring-up plan with a record sheet |
| `arduino/plotter_motor_test/` | Build-time motor and limit-switch tester (runs instead of GRBL) |
| `arduino/FLASHING_GRBL.md` | How to flash the test sketch and stock GRBL 1.1h, and load the settings |
| `arduino/grbl_settings.txt` | GRBL settings for this machine (bring-up version) |

Safety: never plug or unplug a motor or driver with the 24 V supply on.
