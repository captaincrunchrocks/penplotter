# A5 Pen Plotter rev 2 — Electronics commissioning plan

Do these stages in order. Each one ends with a **Pass** line; don't start the next stage until it passes.
Write your measurements in the **Record sheet** at the end. The software uses those numbers (`$3`, `$23`, steps/mm, Vref, acceleration).

> **Three rules for the whole process**
> 1. **Never plug or unplug a motor, or remove a driver, while the 24 V supply is on.** It destroys the TMC2208. Switch off, then wait until the shield's LED is out before touching anything.
> 2. **No pen in the clip** until homing works (Stage 6). The Z slide falls under gravity whenever the motors are off, and also during every Uno reset.
> 3. Keep one hand near the **rocker switch** for every first move. Until the software has a STOP button, the rocker switch is your emergency stop.

---

## Stage 0 — Prepare (while the code is being written)

### Tools and parts
| Item | Why |
|---|---|
| Digital multimeter with sharp probes | Coil pairs, polarity, 5.10 V, Vref |
| Ceramic or plastic trim screwdriver | Vref pots (a metal one can short the pot to the heatsink) |
| 0.5 mm² red/black wire, thin signal wire, heat-shrink, ferrules or crimps | Power chain, switches |
| Masking tape + marker | Label every cable at **both** ends (X, Y-L, Y-R, Z, X-SW, Y-SW, Z-SW, +24, GND) |
| 10 µF electrolytic capacitor (≥ 10 V), optional | Stops the Uno resetting (and the pen dropping) every time the serial port opens; see Stage 5.6 |
| 1 spare TMC2208 if you can get one | If one fails during bring-up, you can keep going |
| A 100 mm steel rule and a set of 0.1 / 0.5 mm shims or feeler gauges | Calibration square and bed flatness |
| Scrap A5 paper (120–200 g/m²), one felt-tip pen | First plots; felt-tips forgive pen-height errors |

### Laptop (Windows)
- [ ] Arduino IDE 2.x installed.
- [ ] If the Uno is a clone with a **CH340** USB chip (the chip near the USB socket is labelled CH340), install the CH340 driver. Check Device Manager → Ports shows `USB-SERIAL CH340 (COMx)` or `Arduino Uno (COMx)`. **Write down the COM number.**
- [ ] Python 3.11 or newer (`py --version`), and Git.
- [ ] Optional: Universal Gcode Sender (UGS) as a stopgap GRBL console until our tool is ready.
- [ ] Raspberry Pi Imager; flash Raspberry Pi OS Lite 64-bit with hostname `plotter`, your Wi-Fi and SSH enabled. (Not needed until Stage 7.)

**Pass:** tools on the bench, cables labelled, laptop sees the Uno on a COM port.

---

## Stage 1 — Bench checks, nothing powered

### 1.1 Motors (all four)
1. Measure resistance between the 4 wires of each motor cable. Two pairs should read about **35 Ω**. Every other combination should be open (OL).
2. Mark the pairs (e.g. A+/A− and B+/B−) on the plug. On the shield, one pair must go to the driver's 1A/1B pins and the other pair to 2A/2B.
3. All four plugs must use the **same** wire order. If one motor's colours are in a different order from the others, fix it now.

### 1.2 Limit switches (three)
- COM–NO: **open** when released, **~0 Ω** when the lever is pressed. Make sure you are not wired to NC.
- Each switch should click **1–2 mm before** its hard stop when you push the axis by hand.

### 1.3 CNC Shield V3
- [ ] **Microstep jumpers:** M0 + M1 fitted, M2 empty, under **all four** sockets (gives 1/16 on the TMC2208).
- [ ] **A-axis clone jumpers:** the two jumpers next to the A socket on **Y-STEP** and **Y-DIR**.
- [ ] **Electrolytic capacitor** near the power terminal: read its voltage rating. It must be **≥ 35 V** for a 24 V supply. Some cheap clones ship with lower-rated parts; replace it if it is below 35 V.
- [ ] Inspect the solder side for bridges or flux blobs, especially around the power terminal.
- [ ] Nothing in the **Z+/Z−** header (D11 is the spindle PWM output in GRBL 1.1).

### 1.4 Drivers (TMC2208 V1.2)
- [ ] Each driver goes in with its **EN pin at the shield's EN corner**. Check all four twice: a reversed driver burns out at power-up.
- [ ] Heatsinks stuck on the chip, not touching any pins.

### 1.5 Power chain (adapter unplugged)
- [ ] DC jack centre pin goes to the **+** side. Check continuity from the jack centre pin, through the rocker switch, to the shield's **+** terminal and the buck **IN+**.
- [ ] GND goes from the jack sleeve straight to the shield **−** and the buck **IN−**.
- [ ] Switch off: no continuity from the jack centre pin to the shield +. Switch on: continuity.
- [ ] No short: the shield + and − terminals do **not** read ~0 Ω to each other. A slowly rising reading, as the capacitor charges, is normal.
- [ ] Buck **OUT** is **not yet connected to the Pi**.

**Pass:** all the boxes above are ticked and the Record sheet has the motor resistances.

---

## Stage 2 — First power: supply and buck only (no Pi, no motors)

1. Drivers fitted, **motors unplugged**, Pi not connected, Uno USB not connected.
2. Plug the adapter in, switch on. Measure at the shield terminal: **23.5–24.5 V**, correct polarity.
3. Measure buck OUT, then turn its trimmer to **5.10 V**.
4. Touch-test after 1 minute: nothing warm.
5. Switch off and unplug.

**Pass:** 24 V at the shield, 5.10 V at the buck, nothing warm.

---

## Stage 3 — Uno + test sketch (logic only)

1. Uno on the laptop USB only; 24 V **off**.
2. Upload `arduino/plotter_motor_test.ino` (it comes with the software). Open Serial Monitor at **115200**.
3. Press each limit switch by hand. The sketch reports X, Y and Z (Z is read from **D12 / SpnEn**).

**Pass:** all three switches read correctly. Swap any crossed wires now.

---

## Stage 4 — Driver current (Vref), motors still unplugged

On a TMC2208 the current is set by Vref alone, so you can set it safely with no motors connected. That saves plugging motors in while the current is still unknown.

1. Uno on USB, 24 V **on**, motors unplugged.
2. Meter black probe on GND, red probe on the pot's metal top. Turn with the ceramic screwdriver.
3. Set each driver to **0.42 V** to start (about 0.30 A with the common V1.2 formula Vref ≈ I_rms × 1.41). Check your seller's page for the exact formula on your boards.
4. Write all four values on the Record sheet.
5. **Switch off, wait for the LEDs to go out**, then plug in the four motors (X → X, Y-left → Y, Z → Z, Y-right → A), all with the same plug orientation.

**Pass:** four Vref values between 0.42 and 0.49 V; motors plugged in with power **off**.

---

## Stage 5 — Motion with the test sketch, then GRBL

### 5.1 Each axis, 10 mm moves (test sketch)
Put the gantry and head roughly in the middle by hand first. Switch on 24 V.

| Command | Expected | If wrong |
|---|---|---|
| `x+` | Head moves **right** 10 mm | Note it; we fix direction later with `$3` |
| `y+` | Gantry moves **away from you** 10 mm, **both sides together** | Gantry twists or buzzes: the Y motors are fighting. **Power off**, turn the Y-right (A) plug around |
| `z+` | Pen slide **lifts** | Note it |

- If a motor buzzes but doesn't turn: one coil is open or wired to the wrong pins. Power off and recheck Stage 1.1.
- After **10 minutes** of moves, motors should be warm, never too hot to hold. Drivers can be hot but not burning.

### 5.2 Flash GRBL 1.1h (stock)
Follow `arduino/FLASHING_GRBL.md`. Serial Monitor at 115200 must show `Grbl 1.1h ['$' for help]`.
Don't worry about the `ALARM` state: with homing enabled, GRBL always starts in Alarm.

### 5.3 Load settings
Send the lines in `arduino/grbl_settings.txt` (bring-up version: `$22=0`, `$20=0`). Send `$$` and check `$100=80`, `$101=80`, `$102=50.93`, `$1=255`.

### 5.4 Directions
Send `$X` (unlock). Jog 10 mm on each axis (`$J=G91 G21 X10 F500`, etc.).
X+ must go **right**, Y+ **away from you**, Z+ **up**. If not, add up the bits of the wrong axes (X = 1, Y = 2, Z = 4) and send `$3=<sum>`. **Record the final `$3`.**

### 5.5 Switches in GRBL
Send `?` while holding each lever down. The status shows `Pn:X`, `Pn:Y` or `Pn:Z`.

### 5.6 Does the pen slide drop on connect?
With Z lifted, close and reopen the serial connection. Watch the Z slide.
- **It drops:** opening the port resets the Uno, and the drivers turn off for 1–2 s. Options:
  - a) Fit the 10 µF capacitor between the Uno's **RESET** and **GND** pins (+ leg to RESET). You must **remove it to re-flash**.
  - b) Add a light spring or friction to the Z slide.
  - c) Live with it: the software will always re-home after connecting.
- Record what you see. The software design depends on it.

**Pass:** directions correct, three switches seen in `Pn:`, `$3` recorded, Z-drop behaviour recorded.

---

## Stage 6 — Homing, soft limits, first marks

1. Send `$22=1`, then `$H`. Z rises first, then X goes left and Y goes back, each touching its switch twice.
   - Axis runs away from its switch: **power off** (or send the reset byte with Ctrl-X in UGS), flip that axis's bit in `$23`.
   - `ALARM:8`: the switch is still pressed after pull-off. Raise `$27`, e.g. 2.0, or move the switch.
2. Home **5 times in a row** without a failure, then send `$20=1` (soft limits).
3. **Jog slowly to all four corners** at F1000 and watch the gantry cables for snags.
4. **Bed flatness check.** Put the pen in the clip now. Set Z0 at the bed centre with a sheet of paper as a feeler gauge. Then jog to the 4 corners of the A5 area and find where the paper just drags. Record the Z at each point. A spread **over 0.3 mm** will show up as skipped or heavy lines with a rigid holder: shim the bed or loosen and re-seat the plate screws.
5. **Calibration square:** plot a 100 mm square (we'll supply the G-code). Measure X and Y. New steps/mm = 80 × 100 / measured.

**Pass:** 5 clean homings, soft limits on, corners reachable, flatness and the square recorded.

---

## Stage 7 — Raspberry Pi (only after the machine works over the laptop)

1. 24 V **off**. Connect buck OUT+ → Pi **pin 2**, OUT− → Pi **pin 6**. Check with a pinout diagram first. 24 V on pin 2 kills the Pi.
2. Power on. Measure 5 V on Pi pin 2 while the Pi is booting **and** while the motors are moving: it must stay **≥ 4.95 V**. If it sags, raise the buck to 5.15 V, or use thicker or shorter wires.
3. SSH in: `vcgencmd get_throttled` must print `throttled=0x0` after a 10-minute plot.
4. OLED: `i2cdetect -y 1` shows `3c`.
5. Move the Uno's USB cable from the laptop to the Pi.

**Pass:** throttled = 0x0 under load, OLED at 0x3C.

---

## Record sheet

| Item | Value |
|---|---|
| Uno USB chip (ATmega16U2 / CH340) and laptop COM port | |
| Motor coil resistance X / Y-L / Y-R / Z (Ω) | / / / |
| Shield capacitor voltage rating | |
| Supply at the shield (V) | |
| Buck OUT, no load / Pi booted / motors moving (V) | / / |
| Vref X / Y / Z / A (V) | / / / |
| Y-R plug reversed? (Y/N) | |
| Motor temperature after 10 min (cool / warm / hot) | |
| Final `$3` | |
| Final `$23` | |
| `$27` pull-off used | |
| Z slide drops on serial connect? (Y/N); fix chosen | |
| Homing 5/5 success? | |
| Bed Z at front-left / front-right / centre / back-left / back-right (mm) | / / / / |
| 100 mm square: measured X / Y (mm) → new `$100` / `$101` | / → / |
| Highest clean draw speed per pen type (mm/min) | |
| `get_throttled` after 10 min plot | |
