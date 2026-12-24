# Plotter software: install and use (Windows PC, USB to the Uno)

**A5 Plotter** is a Windows desktop app: it opens in its own window, talks to the Uno over USB, and updates itself from GitHub Releases. The same code will later run on the Raspberry Pi as a web page.

> Safety: power **off** (24 V rocker) before touching any motor plug or driver. No pen in the clip until directions and homing are verified. The red **STOP** button does a safe stop: hold, reset, pen up.

## 1. Install

There are two ways. **Use the Python install** if Windows Smart App Control blocks the `.exe` (error "An Application Control policy has blocked this file").

### A. Python install (recommended: nothing for Smart App Control to block)
The app runs as plain `.py` files on the official python.org Python, which Microsoft trusts because it is signed. The window is Microsoft Edge in app mode: no address bar or tabs. No `.exe` is ever downloaded, so updates are never blocked.

1. **Install Python** (once): download **Python 3.12** from python.org (Downloads → Windows → "Windows installer (64-bit)") and run it. The defaults are fine.
2. **Download the setup file:** on the repository's **Releases** page, open the newest release and download **`A5Plotter-setup.py`**.
3. **Double-click `A5Plotter-setup.py`.** A black window shows the progress for 1–3 minutes; it needs internet. It:
   - downloads the newest version and checks its SHA-256;
   - installs it in `C:\Users\<you>\AppData\Local\A5 Plotter (Python)`;
   - creates **A5 Plotter** on the desktop and in the Start menu, plus **A5 Plotter (simulator)** in the Start menu.
4. Answer **Y** to start it now. From then on, use the desktop icon.

- If double-clicking opens the file in an editor instead: right-click it, choose **Open with → Python**.
- Run the setup again at any time to repair the install. Your settings and files are kept.
- **To uninstall:** delete the folder `AppData\Local\A5 Plotter (Python)` and the shortcuts.

### B. Installer (.exe)
1. On the **Releases** page, download `A5Plotter-<version>-setup.exe` and run it. It installs for your Windows user only, so it needs no admin password.
2. If SmartScreen says "Windows protected your PC": click **More info**, then **Run anyway**. If **Smart App Control** blocks it, use the Python install instead.
3. Start **A5 Plotter** from the Start menu.

Logs go to `C:\Users\<you>\plotter-data\logs\plotter.log`.

### Updates
- **Settings → Software → Check for updates.** The app also checks at start-up; untick "Check when the app starts" to stop that.
- If a newer version exists, a blue bar appears:
  - **Python install:** click **Download and prepare update**. The app downloads it, checks its SHA-256 and installs the libraries; the plotter keeps working meanwhile. Then click **Install and restart**: the window closes and reopens with the new version. The previous version is kept, and a failed update never touches the working one.
  - **.exe install:** click **Download update**, then **Install and restart**. If Windows blocks the installer, click **Open download folder** and run it by hand.
- Updates never install by themselves, and never while a plot is running. The USB connection is closed during the update; the motors stay powered.
- The repository's releases must be public.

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
   python -m plotter.desktop          # app window (pywebview, else Edge app window)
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
| **Printer setup** | Step-by-step wizard. The Start step has a **distance check**: it shows `$100`/`$101`/`$102` and warns if they are GRBL's factory 250 (lengths then come out several times too small), sets the plotter's values for 1/16 or 1/8 step with a confirm, and a **ruler check** moves an axis a set distance away from its switch so you can measure it and correct its steps/mm. Then: home (soft limits are turned off while measuring), jog each axis to its far end and click **Record** (the screen shows how far it has moved from home), then **Save to the Uno** writes `$130`/`$131`/`$132` (measured travel + pull-off, rounded down) and `$20=1` after a confirm, and asks you to home again. If measuring doesn't work, **Or type the travel yourself** saves typed values. Then **Pen height**: lower the pen until it touches the paper, **Pen touches paper** stores Z0 and checks there's room for pen-up and pen-down; set and test pen-up height and pen-down depth. |
| **Paper setup** | Paper size: A4/A5/A6/Letter or any custom width × height, plus margin (saved on the laptop). **Mark front-left corner** stores the paper origin (`G10 L20 P1 X0 Y0`). **Use this corner for the size** reads the size from the back-right corner, for any paper. **Trace the outline** runs the pen (up) round the paper edge. The app checks that the paper fits inside the machine travel from that corner. Text and files on the Plot tab are placed inside this paper and margin. |
| **Plot** | **Write text:** type text, choose a font (single-line plotter fonts: Simple, Roman, Times, Script, Cursive, Gothic…), letter height (capital letters, mm), line and letter spacing, alignment and wrapping, then **Prepare text**. The text is laid out inside the page margins (top line at the back of the paper) and saved as an SVG in the file list. English letters, digits and punctuation only. **Or** upload an SVG or G-code file. Choose page / fit / margin / rotation / mirror / speed. **Prepare** shows a preview (pen down dark, pen-up travel red dashed, front of the machine at the bottom), stroke count, distances, a time estimate, and the machine-travel check. Then **Frame page** (traces the paper outline with the pen up), **Start**, **Pause**, **Resume**. |
| **Console** | Live log of everything sent and received. Errors and alarms are translated into text. Raw commands go here; `$` writes ask for confirmation. |
| **Settings** | Pen heights, speeds, margins (saved on the laptop). GRBL settings: **Read $$**, edit one setting, **Apply plotter defaults** (sends only what differs from `arduino/grbl_settings.txt`, after showing you the list), **Backup to file**. |

## 5. Safety rules built into the software

- **Character-counting streaming.** Never more than 127 bytes are in GRBL's 128-byte buffer.
- **STOP** = feed hold, wait until the machine has stopped (`Hold:0`), reset (position kept), then pen up. It never resets while moving, because that loses position (ALARM 3).
- **Errors and disconnects.** If GRBL rejects a line during a job, the job stops safely. If USB drops mid-job, the job is marked failed and is never resumed blindly. The software reconnects by itself when you plug back in, and tells you to home.
- **EEPROM writes need confirmation.** GRBL settings are only written after a confirm dialog. `$1` is refused unless it's 255, because otherwise the motors switch off and the pen slide drops.
- **Apply plotter defaults never touches `$3`, `$20` or `$22`.** Those are your direction mask, soft limits and homing, and you set them yourself during bring-up.
- **No auto-start.** Jobs never start on upload or on start-up. Start always asks first.
- **Paper size.** Since the 11 Dec 2026 rebuild the bed is about 330 mm wide (X, head) and 220 mm deep (Y, gantry): TODO(owner) measure. **A5 portrait** (148 × 210) is the default and fits. **A4 landscape** (297 × 210) fits if the measured travel is at least 297 mm in X and 210 mm in Y. **A4 portrait** (297 mm deep) does not fit the Y travel: use A4 landscape, or "A4 artwork rotated" for portrait artwork. Any page wider or deeper than the drawing area (GRBL's `$130` × `$131`) is refused.
- **Machine travel check.** Once homing is on (`$22=1`) and the machine is homed, a job that would leave the machine travel (`$130` × `$131` × `$132`, read from GRBL) is refused, and the message says which edge and by how much. With homing still off (bring-up) the check is advisory only, because machine coordinates are just wherever the gantry was at power-on: use **Frame page** first.
- **Jogging near the ends.** Once homed with soft limits on (`$20=1`), a jog step that would go past the end is shortened so the axis stops at the limit (a message says so). GRBL itself would refuse the whole step and not move at all.
- **Park after a job (v0.8.9, default).** When a plot finishes, the pen first rises as high as Z goes (1 mm below the top switch's pull-off point), and only then moves to the machine's back-left corner, so the paper is clear to take out. This uses machine coordinates (`G53`) and needs homing on (`$22=1`). With homing off, the pen stays at pen-up height and goes to the paper's back-left corner instead. Settings → After job also offers "go to origin" and "stay". If the head parks back-right or front-left instead, the direction mask (`$3`) is wrong: fix homing first.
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
   - installs the Python package end-to-end on the Windows build machine and starts it;
   - publishes a Release with `A5Plotter-0.4.1-setup.exe`, `A5Plotter-0.4.1-source.zip` (each with a `.sha256` file) and `A5Plotter-setup.py`.
4. Installed apps find the new release at their next update check.

Every push also runs the tests on Windows and Linux (`.github/workflows/ci.yml`).

## 7b. Pi Touch screen

While the app runs it writes `~/.pitouch/status/plotter.json` every 5 seconds: state (offline, idle, homing, plotting, paused, alarm, closed), whether it is homed, the current plot's name, progress and time left, and the last alarm or error. The Pi Touch checker on the same PC sends it to the Pi Touch screen. The app itself sends nothing over the network.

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
| `plotter/updater.py` | GitHub Releases check, verified download, install (.exe or Python mode) |
| `plotter/pitouch_status.py` | Pi Touch status file (`~/.pitouch/status/plotter.json`, every 5 s) |
| `plotter/pyinstall.py` | The Python install: versions folder, launcher, shortcuts (.lnk without COM) |
| `packaging/` | PyInstaller spec, Inno Setup installer script, app icon |

Not done yet (later milestones): Pi install and systemd services, OLED, under-voltage monitor, hatch fills, multi-pen jobs, password.
