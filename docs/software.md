# Plotter software: install and use (Windows PC, USB to the Uno)

**A5 Plotter** is a Windows desktop app: it opens in its own window, talks to the Uno over USB, and updates itself from GitHub Releases. The same code will later run on the Raspberry Pi as a web page.

> Safety: power **off** (24 V rocker) before touching any motor plug or driver. No pen in the clip until directions and homing are verified. The red **STOP** button does a safe stop: hold, reset, pen up.

## 1. Install

### The normal way: installer from GitHub Releases
1. Open the repository's **Releases** page on GitHub.
2. Download `A5Plotter-<version>-setup.exe` and run it. It installs for your Windows user only, so it needs no admin password.
3. Windows SmartScreen may say "Windows protected your PC", because the app isn't code-signed. Click **More info**, then **Run anyway**.
4. Start **A5 Plotter** from the Start menu. There's also an **A5 Plotter (simulator)** shortcut for practising without the machine.

The app window uses Microsoft Edge WebView2, which is already part of Windows 10/11. Logs go to `C:\Users\<you>\plotter-data\logs\plotter.log`.

### Updates
- **Settings → Software → Check for updates.** It also checks automatically at start-up; untick "Check when the app starts" to turn that off.
- When a newer version exists, a blue bar appears at the top. Click **Download update**, then **Install and restart**.
- The installer is checked against its published SHA-256 before it runs.
- Updates never install by themselves, and never while a plot is running.
- The USB connection is closed during the update; the motors stay powered.
- **The repository's releases must be public.** GitHub won't serve releases of a private repository to an app without a token. While the repo is private, the check says "No public release found", and you can install updates by hand from the Releases page.

### From source (for development)
1. Install **Python 3.11 or newer** from python.org. Tick **"Add python.exe to PATH"**.
2. Install **Git for Windows**.
3. In **PowerShell**:
   ```powershell
   cd $HOME\Documents
   git clone https://github.com/captaincrunchrocks/penplotter.git
   cd penplotter
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   python -m plotter.desktop          # app window
   python -m plotter.desktop --sim    # app window, simulated machine
   python -m plotter.app --sim        # plain web server + browser (as on the Pi)
   ```
   If PowerShell refuses `Activate.ps1`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

## 2. Try it with the simulator first (no hardware)

Start **A5 Plotter (simulator)** from the Start menu (or `python -m plotter.desktop --sim`). The app opens with a simulated GRBL (blue **SIM** tag). Everything works: jogging, homing, plotting, STOP. Use it to learn the buttons without risk. `--sim-speed 5` makes the simulated machine 5x faster.

## 3. Use it with the plotter

1. GRBL 1.1h must be flashed on the Uno (`arduino/FLASHING_GRBL.md`). The test sketch won't answer.
2. **Close the Arduino Serial Monitor and UGS.** Only one program can use the COM port.
3. Plug in USB, then start **A5 Plotter**. The app does not connect by itself, because connecting resets the Uno.
4. Pick your **COMx** port at the top, then click **Connect**.
   - Connecting resets the Uno; GRBL's banner appears in the Console tab.
   - With homing on (`$22=1`), GRBL starts in **ALARM**. That's expected: click **Home**.
5. Close the window to quit. If a plot is running, the app asks first and then stops it safely.

The port you used is remembered in `C:\Users\<you>\.config\plotter\settings.json`. Uploads and prepared G-code go in `C:\Users\<you>\plotter-data\`.

## 4. The tabs

| Tab | What it's for |
|---|---|
| **Move** | Position (work G54 and machine), pen indicator (UP / DOWN / LIFTING, with a gauge: orange tick = drawing height, white = paper, green = pen-up height; a "?" means the pen-down height is not set yet), switch indicators (`Pn:`), jog 0.1/1/10/50 mm (arrow keys, PgUp/PgDn for Z, Esc cancels), pen up/down, Home, Unlock, Go to origin, **Set page origin here** (`G10 L20 P1 X0 Y0`), **Set pen-down height** (`G10 L20 P1 Z0`). |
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

## 7. Publishing a new version

1. Change `__version__` in `plotter/__init__.py` (for example `0.4.1`) and commit.
2. Tag and push:
   ```bash
   git tag v0.4.1
   git push origin v0.4.1
   ```
3. GitHub Actions (`.github/workflows/release.yml`) then:
   - checks the tag matches `__version__`;
   - runs the tests;
   - builds the app with PyInstaller and starts it once as a smoke test;
   - builds the installer with Inno Setup;
   - publishes a Release with `A5Plotter-0.4.1-setup.exe` and its `.sha256` file.
4. Installed apps find the new release at their next update check.

Every push also runs the tests on Windows and Linux (`.github/workflows/ci.yml`).

## 8. For developers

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
| `plotter/desktop.py` | Windows app window (pywebview), logging, close-while-plotting guard |
| `plotter/updater.py` | GitHub Releases check, verified download, silent install |
| `packaging/` | PyInstaller spec, Inno Setup installer script, app icon |

Not done yet (later milestones): Pi install and systemd services, OLED, under-voltage monitor, hatch fills, multi-pen jobs, password.
