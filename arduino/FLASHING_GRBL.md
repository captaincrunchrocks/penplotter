# Flashing the Uno: test sketch first, then GRBL 1.1h

The Uno runs **one program at a time**. During the build you load the **motor test sketch**; once the machine is wired you replace it with **stock GRBL 1.1h**. You can switch back and forth as often as you like. Neither one erases GRBL's saved settings (EEPROM).

> Safety: power **off** (24 V rocker) before touching any motor plug or driver. No pen in the clip while testing.
> If you fitted the 10 µF anti-reset capacitor (commissioning plan 5.6, option A), **remove it before uploading anything**.

## You need
- Arduino IDE 2.x on the laptop.
- The Uno on USB. Your board uses the 16U2 USB chip, so Windows shows **Arduino Uno (COMx)** with no extra driver.
- In the IDE: **Tools → Board → Arduino Uno**, and **Tools → Port → COMx**.

---

## A. Motor test sketch (during the build)

1. Open `arduino/plotter_motor_test/plotter_motor_test.ino` in the Arduino IDE. The folder and the file must keep the same name.
2. Click **Upload** (→ arrow).
3. Open **Serial Monitor**: **115200 baud**, line ending **Newline**.
4. You should see `A5 pen plotter - motor and switch tester (not GRBL)` and the help text.

| Type | What happens |
|---|---|
| `s` | Status: switches, microstepping, direction flips, the `$3` value to use later |
| `w` | Live switch view. Press each lever and check X, Y and Z change. Enter stops. |
| `x+` `x-` `y+` `y-` `z+` `z-` | Move 10 mm, slowly |
| `x+25`, `y-2.5` | Move a set distance (max 50 mm) |
| `ix` `iy` `iz` | Flip an axis that goes the wrong way. The sketch prints the GRBL `$3` that matches. |
| `m8` / `m16` | Tell the sketch your microstepping: **m8** with no M0/M1 jumpers, **m16** with jumpers |
| `on` / `off` | Drivers on/off. **off lets the pen slide drop.** |

- Any key + Enter during a move stops it.
- A move towards a pressed switch is refused, and a move towards home stops when the switch closes.

**Check you want to see:**
- `x+` moves the head **right**.
- `y+` moves the gantry **away from you**, with **both sides together**.
- `z+` **lifts** the pen slide.
- Fix any wrong one with `ix` / `iy` / `iz` and note the `$3` it prints.
- **Jumper check:** with the motor loose on the bench, `x+40` should turn the shaft **exactly one turn** at 1/16, after `m16`. Half a turn means the M0/M1 jumpers are missing.

---

## B. GRBL 1.1h (stock, unmodified)

### B1. Get GRBL into the Arduino IDE
1. Download the GRBL source from **github.com/gnea/grbl**: green **Code** button → **Download ZIP**, or the latest v1.1h release.
2. Unzip it. Inside is a folder called **`grbl`** that contains `grbl.h`, `config.h`, etc. That inner folder is the library, **not** the top-level folder.
3. Copy that inner `grbl` folder into your Arduino libraries folder: `Documents\Arduino\libraries\grbl`.
4. Restart the Arduino IDE.

Do **not** edit `config.h` or any other GRBL file. This project uses stock GRBL only.

### B2. Upload
1. **File → Examples → grbl → grblUpload**. Scroll down under "Examples from Custom Libraries" if needed.
2. Board **Arduino Uno**, port **COMx** → **Upload**. It takes a minute and uses nearly all of the Uno's flash. That's normal.
3. Serial Monitor at **115200**, line ending **Newline**. Press the Uno's reset button. You should see:
   ```
   Grbl 1.1h ['$' for help]
   ```
4. Type `$I`. It shows the version and build date. Type `$$` to list the current settings.

### B3. Load the plotter settings
1. If this Uno ran a different GRBL before, start clean with `$RST=$`. That restores GRBL's defaults; it doesn't touch your G54 origin.
2. Open `arduino/grbl_settings.txt`. Send **only the lines that start with `$`**, one at a time. Each should answer `ok`. Comment lines (`#`) would give an error, so skip them.
3. Use your own `$3` from the test sketch instead of `$3=0`.
4. Send `$$` and check `$1=255`, `$10=3`, `$100=80.000`, `$101=80.000`, `$102=50.930`, `$130=249.000`, `$131=198.000`, `$132=32.000`.
5. Settings live in EEPROM: send them once, not repeatedly.

### B4. First moves under GRBL
- After every power-up or reset GRBL may report `ALARM` or `[MSG:'$H'|'$X' to unlock]`. With homing off (`$22=0`) send `$X` to unlock.
- Jog test: `$J=G91 G21 X10 F500`, `$J=G91 G21 Y10 F500`, `$J=G91 G21 Z5 F300`.
- Then carry on with **docs/commissioning.md, Stage 5.5 onwards** (switches in `?` status, homing, soft limits).

### Going back to the test sketch
Upload `plotter_motor_test.ino` again (section A). GRBL's settings stay in EEPROM and are there again the next time you flash GRBL.

---

## Troubleshooting and background

| Symptom | Cause / fix |
|---|---|
| Upload fails: `Access is denied` / `port busy` | Another program has the COM port open (Serial Monitor in a second window, UGS, Cura...). Only one program can use the port at a time. Close it and upload again. |
| Compile warning `Low memory available, stability problems may occur` | Normal for GRBL. It is built to use almost all of the Uno's RAM. Upload anyway. |
| `grbl` doesn't appear under File → Examples | The wrong folder was copied: `libraries\grbl` must contain `grbl.h` directly, not another `grbl-1.1h...` folder. Restart the IDE after fixing. |
| Garbage text in Serial Monitor | Baud is not 115200. |
| Nothing appears after the port opens | Press the Uno's reset button, or send `$I`. |
| `error:3` on a `$` line | Typo or extra text. Send exactly `$100=80.000` with no comment. |
| `error:20` / `error:2` | A comment or blank text was sent. Skip `#` lines. |
| A one-off message about restoring defaults or `error:7` right after the first flash | GRBL found blank or old settings and wrote its defaults. Normal once; then load our settings. |
| A setting reads back wrong in `$$` | Send that one line again and recheck. |
| Motors switch off a moment after each move | `$1` is still the default (25). Send `$1=255`. |

**Why one line at a time:** GRBL stores each `$` setting in EEPROM, and while it writes, it ignores incoming serial characters. If you paste a block of lines, characters get lost and settings end up partly written. Send one line, wait for `ok`, then send the next. The plotter software will do it the same way, one line at a time after you confirm.

**Pins:** stock GRBL 1.1h for the Uno uses exactly this shield's pin map: STEP D2/D3/D4, DIR D5/D6/D7, EN D8, limits X D9, Y D10, **Z D12** (GRBL moves Z-limit to D12 because the variable spindle uses D11). No `config.h` change is needed.

**Useful commands:**
| Command | What it shows |
|---|---|
| `$I` | Version and build |
| `$$` | All settings |
| `$#` | Work offsets (G54 etc.) |
| `$G` | Parser state (G21 mm, G90 absolute ...) |
| `?` | Live status, e.g. `<Idle\|MPos:0.000,0.000,0.000\|Bf:15,128\|FS:0,0>`; `Pn:` appears when a switch is pressed |
| `$X` | Unlock after an alarm |
| Ctrl-X (0x18) | Soft reset. Serial Monitor can't send it, use UGS. |
