# Plotter software: install and use (Windows laptop, USB to the Uno)

The same program will later run on the Raspberry Pi. For now it runs on your laptop and talks to the Uno over USB. You use it in your web browser at **http://localhost:8080**.

> Safety: power **off** (24 V rocker) before touching any motor plug or driver. No pen in the clip until directions and homing are verified. The red **STOP** button does a safe stop: hold, reset, pen up.

## 1. Install (once)

1. Install **Python 3.11 or newer** from python.org. On the first installer screen tick **"Add python.exe to PATH"**.
2. Install **Git for Windows** (git-scm.com).
3. Open **PowerShell** and run:
   ```powershell
   cd $HOME\Documents
   git clone https://github.com/captaincrunchrocks/penplotter.git
   cd penplotter
   git checkout docs/commissioning-plan
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
   If PowerShell refuses `Activate.ps1`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and try again.

## 2. Try it with the simulator first (no hardware)

```powershell
cd $HOME\Documents\penplotter
.venv\Scripts\Activate.ps1
python -m plotter.app --sim
```
The browser opens on http://localhost:8080 with a simulated GRBL (blue **SIM** tag). Everything works: jogging, homing, plotting, STOP. Use it to learn the buttons without risk. `--sim-speed 5` makes the simulated machine 5x faster.

## 3. Use it with the plotter

1. GRBL 1.1h must be flashed on the Uno (`arduino/FLASHING_GRBL.md`). The test sketch won't answer.
2. **Close the Arduino Serial Monitor and UGS.** Only one program can use the COM port.
3. Plug in USB, then start:
   ```powershell
   python -m plotter.app
   ```
4. Pick your **COMx** port at the top, then click **Connect**.
   - Connecting resets the Uno; GRBL's banner appears in the Console tab.
   - With homing on (`$22=1`), GRBL starts in **ALARM**. That's expected: click **Home**.
5. Stop the program with **Ctrl+C** in PowerShell.

The port you used is remembered in `C:\Users\<you>\.config\plotter\settings.json`. Uploads and prepared G-code go in `C:\Users\<you>\plotter-data\`.

## 4. The tabs

| Tab | What it's for |
|---|---|
| **Move** | Position (work G54 and machine), switch indicators (`Pn:`), jog 0.1/1/10/50 mm (arrow keys, PgUp/PgDn for Z, Esc cancels), pen up/down, Home, Unlock, Go to origin, **Set page origin here** (`G10 L20 P1 X0 Y0`), **Set pen-down height** (`G10 L20 P1 Z0`). |
| **Plot** | Upload an SVG or G-code file. Choose page / fit / margin / rotation / mirror / speed. **Prepare** shows a preview (pen down dark, pen-up travel red dashed, front of the machine at the bottom), stroke count, distances, a time estimate, and the machine-travel check. Then **Frame page** (traces the paper outline with the pen up), **Start**, **Pause**, **Resume**. |
| **Console** | Live log of everything sent and received. Errors and alarms are translated into text. Raw commands go here; `$` writes ask for confirmation. |
| **Settings** | Pen heights, speeds, margins (saved on the laptop). GRBL settings: **Read $$**, edit one setting, **Apply plotter defaults** (sends only what differs from `arduino/grbl_settings.txt`, after showing you the list), **Backup to file**. |

## 5. Safety rules built into the software

- **Character-counting streaming.** Never more than 127 bytes are in GRBL's 128-byte buffer.
- **STOP** = feed hold, wait until the machine has stopped (`Hold:0`), reset (position kept), then pen up. It never resets while moving, because that loses position (ALARM 3).
- **Errors and disconnects.** If GRBL rejects a line during a job, the job stops safely. If USB drops mid-job, the job is marked failed and is never resumed blindly. The software reconnects by itself when you plug back in, and tells you to home.
- **EEPROM writes need confirmation.** GRBL settings are only written after a confirm dialog. `$1` is refused unless it's 255, because otherwise the motors switch off and the pen slide drops.
- **Apply plotter defaults never touches `$3`, `$20` or `$22`.** Those are your direction mask, soft limits and homing, and you set them yourself during bring-up.
- **No auto-start.** Jobs never start on upload or on start-up. Start always asks first.
- **Paper size.** A5 portrait paper is refused (it doesn't fit the 198 mm Y travel). "A5 artwork rotated" turns portrait artwork 90° on a landscape sheet instead.
- **Machine travel check.** Once homing is on (`$22=1`) and the machine is homed, a job that would leave the 249 × 198 × 32 mm travel is refused, and the message says which edge and by how much. With homing still off (bring-up) the check is advisory only, because machine coordinates are just wherever the gantry was at power-on: use **Frame page** first.
- **Orientation.** The SVG's top ends up at the **back** of the paper, so drawings read correctly from the front (tested with `test_files/letter_F.svg`).

## 6. First plot checklist (after commissioning Stages 5–6)

1. Home. Jog the pen tip over the paper's **front-left corner**, then click **Set page origin here**.
2. Lower Z in 0.1 mm steps until the tip just touches the paper, then click **Set pen-down height**. Lift the pen.
3. Upload `test_files/calibration_square.svg`, choose **Actual size**, then **Prepare**, **Frame page**, **Start**.
4. Measure the square. New steps/mm = old × 100 / measured. Change `$100`/`$101` in Settings.
5. Check that the diagonal tick ends up at the **back-left** corner of the square.

## 7. For developers

```powershell
pip install -r requirements.txt
python -m pytest           # all tests use the simulator, never real hardware
ruff check plotter tests
```

Code layout:

| Path | What it holds |
|---|---|
| `plotter/grbl/` | Serial transport, GRBL simulator, controller (streaming, status, safe stop, reconnect), error/alarm text |
| `plotter/geometry/` | SVG loading, page placement and Y flip, simplify, stroke ordering, envelope check, G-code emitter |
| `plotter/jobs.py` | Prepare SVG / G-code into a checked job |
| `plotter/web/` | Flask API, Server-Sent Events, the single-page UI (no CDN, works offline) |
| `plotter/config.py` | App settings with validation |

Not done yet (later milestones): Pi install and systemd services, OLED, under-voltage monitor, hatch fills, multi-pen jobs, password.
