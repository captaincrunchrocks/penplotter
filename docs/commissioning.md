# A5 Pen Plotter rev 2 — Electronics commissioning plan

Do these stages in order. Each one ends with a **Pass** line; don't start the next stage until it passes.
Write your measurements in the **Record sheet** at the end. The software uses those numbers (`$3`, `$23`, steps/mm, Vref, acceleration).

> **Three rules for the whole process**
> 1. **Never plug or unplug a motor, or remove a driver, while the 24 V supply is on.** It destroys the TMC2208. Switch off, then wait until the shield's LED is out before touching anything.
> 2. **No pen in the clip** until homing works (Stage 6). The Z slide falls under gravity whenever the motors are off, and also during every Uno reset.
> 3. Keep one hand near the **rocker switch** for every first move. Until the software has a STOP button, the rocker switch is your emergency stop.
> 4. **Take every board off the breadboard before anything gets power.** A breadboard power rail joins every hole along its length. A driver whose header sits in a rail has all 8 of its pins shorted together. Breadboard contacts also can't carry motor current. Use the breadboard only to hold parts while you inspect them.

---

## Axis layout (rebuild, from the machine photos of 11 Dec 2026)

Switch positions diagram: [limit_switches.svg](limit_switches.svg)

**Front** = the side you sit at (the paper marked "Front" in the photos). **Left** = the paper marked "Left". The electronics now sit on the **right** side.

What moves where (seen in the photos):

| Part | Moves | Motors | Switch | Homes towards |
|---|---|---|---|---|
| **Head** (pen) | **left ↔ right**, along the gantry | **one**, at the gantry's left end | black micro switch on the gantry's **right** end block; the head presses it | **right** |
| **Gantry** (the bar across the bed) | **front ↔ back** | **two**, at the back-left and back-right corners, belts down both side rails | red micro switch on the **right** rail, **front** end; the gantry's right carriage presses it | **front** |
| **Pen slide** | up ↕ down | one | TODO(owner): confirm it is still at the top of the slide | up |

The app always uses **X = left ↔ right (+ = right)**, **Y = front ↔ back (+ = back, away from you)**, **Z + = up**. For this build that means:

| Axis | Part | Shield socket | Switch pins | Homing | Travel |
|---|---|---|---|---|---|
| **X** | head | **X** | head switch → **X−** (D9) | + (right) | about 330 mm (TODO(owner): measure in Printer setup) |
| **Y** | gantry | **Y**, second gantry motor → **A**, A-clone jumpers on the **Y** row | gantry switch → **Y−** (D10) | − (front) | about 220 mm (TODO(owner): measure) |
| **Z** | pen slide | **Z** | **SpnEn** (D12) | + (up) | 32 mm |

Homing mask for this layout: `$23=2` (only Y's bit set). The switch wire follows its axis: if the motor plugs are swapped, the switch wires must be swapped too.

**TODO(owner), not confirmed yet:** whether the plugs already match the table. Test with power on, no homing, 10 mm steps: **▶ must move the head right** and **▲ must move the gantry away from you**. If ▶ moves the gantry instead, the axes are swapped: **power off** (shield LEDs out), then move the plugs, the A-clone jumpers and the switch wires to match the table, then set `$3`, `$23`, `$130`/`$131` again.

Before this rebuild (9 Dec 2026), the front was the electronics side, X was the gantry (two motors on X + A, A cloned from the X row), Y was the head, and the switches were X left / Y back (`$23=1`).

---|---|---|---|---|
| **X** | The whole **gantry**, left ↔ right | **Two**: X-back (back-left corner) → **X**, X-front (front-left corner) → **A** (A copies X through the clone jumpers) | about 220 mm | **right** end (moved 11 Dec 2026; was left), X− pins (D9) |
| **Y** | The **pen head** along the gantry, front ↔ back | **One**: the motor on the gantry's front end → **Y** | about 330 mm | **front** end of the gantry (moved 11 Dec 2026; was back), Y− pins (D10) |
| **Z** | The pen slide, up ↕ down | **One** → **Z** | 32 mm | **top**, SpnEn pins (D12) |

Homing: Z up first, then X **right** and Y **front**: `$23=2` (only Y's bit set). On 11 Dec 2026 the X and Y switches were moved to the opposite ends; before that it was X left / Y back, `$23=1`.

Earlier versions of this plan had the two motors on Y. That was wrong for this machine; everything below uses the layout above.

---

## Your boards (from the bench photos, 4 Dec 2026)

| Board | What the photos show | What it changes |
|---|---|---|
| **Arduino Uno R3** | Through-hole (DIP) ATmega328P; the USB chip is an **ATmega16U2** (square chip by the USB socket, with JP2 and a second ICSP header) | No CH340 driver needed. Windows shows "Arduino Uno (COMx)". The board has a **RESET-EN** solder pad (see 5.6). Its barrel jack and 25 V capacitors must **never** see 24 V. Power the Uno from USB only. |
| **CNC shield** | Red Uno shield, printed "CNC SHIELD VER 4.0", "QYF-0996V5.0" on the back. Same layout as the Protoneer V3 (4 driver sockets, 12–36 V terminal, EN/GND pins, A-clone jumper block, endstop header with SpnEn) | It's a clone, so **check its pin mapping with the meter** (1.3) before trusting the brief's D9/D10/D12 table. The capacitor voltage isn't readable in the photo: check it. |
| **TMC2208 V1.2** | Clone module with a genuine-looking TMC2208 chip. Pins: power side GND, VIO, M2B, M2A, M1A, M1B, GND, VM; logic side DIR, STEP, CLK, PDN, UART, MS2, MS1, EN. Sense resistors confirmed **R100 (0.100 Ω)** | Vref formula is different from the manual's (Stage 4). The shield's M2 jumper would land on **UART**, so leave M2 empty. |
| **Pi power** | **Changed 4 Dec 2026:** the Pi runs from its own **USB-C 5 V 3 A wall adapter**. The buck module is not used. | Simpler and safer: USB-C goes through the Pi's own fuse and protection. The Pi now has a separate power switch from the 24 V motor supply; see the power-up and power-down order in Stage 7. |

---

## Stage 0 — Prepare (while the code is being written)

### Tools and parts
| Item | Why |
|---|---|
| **2.54 mm jumper caps, bag of 20+** | Your shield shipped with none: 8 for microstepping (M0 + M1 × 4) + 2 for the A-axis clone |
| Digital multimeter with sharp probes | Coil pairs, polarity, 5.10 V, Vref |
| Ceramic or plastic trim screwdriver | Vref pots (a metal one can short the pot to the heatsink) |
| 0.5 mm² red/black wire, thin signal wire, heat-shrink, ferrules or crimps | Power chain, switches |
| Masking tape + marker | Label every cable at **both** ends (X-back, X-front, Y, Z, X-SW, Y-SW, Z-SW, +24, GND) |
| 10 µF electrolytic capacitor (≥ 10 V), optional | Stops the Uno resetting (and the pen dropping) every time the serial port opens; see Stage 5.6 |
| 1 spare TMC2208 if you can get one | If one fails during bring-up, you can keep going |
| A 100 mm steel rule and a set of 0.1 / 0.5 mm shims or feeler gauges | Calibration square and bed flatness |
| Scrap A5 paper (120–200 g/m²), one felt-tip pen | First plots; felt-tips forgive pen-height errors |

### Laptop (Windows)
- [ ] Arduino IDE 2.x installed.
- [ ] Plug in the Uno and check Device Manager → Ports shows `Arduino Uno (COMx)`. Your board has the 16U2 USB chip, so no CH340 driver is needed. **Write down the COM number.**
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

### 1.3 CNC shield ("VER 4.0" clone)
- [x] **Capacitors:** your shield has **four** black "Chongx" electrolytics, one per driver. Checked 4 Dec 2026: **50 V** (fine for 24 V). If you only read one, glance at the other three; they should all match.
- [ ] **Microstep jumpers:** M0 + M1 fitted, **M2 empty**, under **all four** sockets. That gives 1/16 on the TMC2208. On these drivers the M2 position is the UART pin, not a microstep pin.
  - **Your shield came with no jumpers at all** (confirmed 4 Dec; the black blocks in the photo are bare pin headers). You need **8 jumper caps** for M0 + M1 on four sockets, plus **2** for the A-axis clone. They're standard **2.54 mm (0.1") jumper caps**; buy a bag of 20+ so you have spares.
  - With no microstep jumpers, the TMC2208 runs at **1/8** instead of 1/16, so every move is **half** the commanded distance with `$100=80`. Stage 5.1 catches this: a 10 mm command that moves about 5 mm means jumpers are missing.
  - Socket layout on your shield: **Z** top-left, **X** top-right, **A** bottom-left (red socket), **Y** bottom-right. Each socket's 4-pin motor header sits just beside its letter.
- [ ] **A-axis clone block** (the 2-row jumper block labelled with X / Y / Z / D12-D13 next to "A.STEP/DIR"): fit exactly **two** jumpers, on **X** for STEP and **X** for DIR (A copies the X gantry motor). **Never** jumper A to **D12/D13**: D12 is your Z limit input. Send me a close-up photo of this block if the labels aren't clear. *(4 Dec: the close-up didn't include this block. It's on the left edge, beside the EN/GND and X/Y/Z/A.STEP/DIR pin column. Confirmed: no jumpers fitted. With no jumpers, the A socket gets no signal and the X-front motor won't move. 9 Dec photo: two jumpers fitted, both on the **X** row at the bottom of the block, nothing on the D12/D13 row. That is correct for this machine.)*
- [ ] **EN/GND pins** next to the reset button: **leave open** for now. Option C in 5.6 uses them.
- [ ] **Pin-mapping check (it's a clone).** Shield on the Uno, everything unpowered, meter on continuity. Shield pin → Uno header pin:

  | Shield pin (signal row of the endstop header) | Must beep to Uno pin |
  |---|---|
  | X− (and X+) | D9 |
  | Y− (and Y+) | D10 |
  | Z− (and Z+) | D11 (stays **unused**) |
  | SpnEn | **D12** (your Z limit) |
  | EN (by the reset button) | D8 |

  The other pin of each endstop pair (the outer row) must beep to **GND**. If anything differs from this table, stop and tell me: the wiring plan changes.
- [x] *(Pin map checked OK, 4 Dec.)*
- [ ] **Find the motor-power holes.** Before fitting drivers, beep from the 12–36 V terminal **+** to each socket. One hole per socket beeps: that's where the driver's **VM** pin goes. Mark it with a dot of marker. The hole next to it should beep to the terminal **−** (driver GND).
- [ ] Inspect the solder side for bridges or flux blobs, especially around the power terminal. The back looked clean in the photo, but check it under a lamp and magnifier.
- [ ] **Shield on the Uno, seating and USB jack.** Push the shield down evenly until its headers bottom out. Then look along the gap at the Uno's **USB-B socket**: its metal shell sits right under the shield's solder joints. Two layers of electrical or Kapton tape on top of the USB shell stop a short. Check the same for the Uno's DC jack, and never plug anything into that jack.
- [ ] Nothing in the **Z+/Z−** header (D11 is the spindle PWM output in GRBL 1.1).

### 1.4 Drivers (TMC2208 V1.2 clone)
- [ ] The labels are on the **underside** of the driver. Each driver goes in with its **VM** pin in the hole you marked in 1.3. That puts **EN** at the shield's EN corner, diagonally opposite VM. Check all four twice: a reversed driver burns out at power-up.
- [x] Sense resistors confirmed **R100** (0.100 Ω), checked 4 Dec 2026. If a replacement driver arrives later, check it again: R110 boards need the other row of the Stage 4 table.
- [ ] **Your V1.2 boards mount chip-down:** the chip and the Vref pot face the shield, and the labelled side with the **gold square (thermal pad)** faces up. Stick the heatsink on that **gold pad**, not touching any pins and **not covering the small hole beside the VM label**. That hole is your access to the pot. Set Vref (Stage 4) before fitting the heatsinks.
- [ ] The microstep jumpers sit **under** the drivers. Fit the M0 + M1 caps first, then seat the drivers. If a driver is already in, pull it straight up with power off, fit the caps, and reseat it with VM in the marked hole.

### 1.5 Power chain (adapter unplugged)
- [ ] DC jack centre pin goes to the **+** side. Check continuity from the jack centre pin, through the rocker switch, to the shield's **+** terminal.
- [ ] GND goes from the jack sleeve straight to the shield **−**.
- [ ] Switch off: no continuity from the jack centre pin to the shield +. Switch on: continuity.
- [ ] No short: the shield + and − terminals do **not** read ~0 Ω to each other. A slowly rising reading, as the capacitor charges, is normal.

**Pass:** all the boxes above are ticked and the Record sheet has the motor resistances.

---

## Stage 2 — First power: 24 V supply only (no Pi, no motors)

1. Drivers fitted (VM in the marked hole), **motors unplugged**, Uno USB not connected. Boards off the breadboard.
2. Plug the 24 V adapter in, switch on. Measure at the shield terminal: **23.5–24.5 V**, correct polarity. Write the actual value down.
3. Touch-test after 1 minute: nothing warm. Drivers with no motors should stay cool.
4. Switch off and unplug.

**Pass:** 24 V at the shield, correct polarity, nothing warm.

---

## Stage 3 — Uno + test sketch (logic only)

1. Uno on the laptop USB only; 24 V **off**.
2. Upload `arduino/plotter_motor_test/plotter_motor_test.ino` (see `arduino/FLASHING_GRBL.md`, section A). Open Serial Monitor at **115200**.
3. Press each limit switch by hand. The sketch reports X, Y and Z (Z is read from **D12 / SpnEn**).

**Pass:** all three switches read correctly. Swap any crossed wires now.

---

## Stage 4 — Driver current (Vref), motors still unplugged

> **Your drivers came set to about 1.3 V** (checked 5 Dec), which is ≈ 1 A with R100: about three times what the 0.35 A motors are rated for. **Never connect motors until every driver reads 0.40 V.**

On a TMC2208 the current is set by Vref alone, so you can set it safely with no motors connected. That saves plugging motors in while the current is still unknown.

1. Uno on USB, 24 V **on**, motors unplugged.
2. The pot is on the underside (chip-down board). Reach it through the **small hole beside the VM label** on the top. Meter black probe on GND, red probe through the hole onto the pot's metal top. Adjust with a ceramic or plastic screwdriver through the same hole, in very small steps (anticlockwise usually lowers it; follow the meter). If you can't reach it: power off, pull the driver, nudge the pot, reseat it and measure again.
3. Set each driver according to the sense resistor you read in 1.4. The motors are rated **0.35 A**. Aim for 0.30–0.33 A.

   | Sense resistor | Formula (TMC2208 datasheet, internal Vref scaling) | Start at | Never above (0.35 A) |
   |---|---|---|---|
   | **R100** (yours, confirmed) | Vref ≈ I_rms × 1.31 | **0.40 V** (≈ 0.31 A) | 0.46 V |
   | R110 (the manual's assumption) | Vref ≈ I_rms × 1.41 | **0.42 V** (≈ 0.30 A) | 0.49 V |

   With R100 resistors the manual's 0.42–0.49 V range gives up to about 0.37 A, which is above the motors' rating. **Use the R100 row: start at 0.40 V, never above 0.46 V.**
4. Write all four values on the Record sheet.
5. **Switch off, wait for the LEDs to go out**, then plug in the four motors (X-back → X, X-front → A, head motor → Y, Z → Z), all with the same plug orientation.

**Pass:** four Vref values in the range for your sense resistor (R100: 0.39–0.46 V); motors plugged in with power **off**.

---

## Stage 5 — Motion with the test sketch, then GRBL

### 5.0 Bench spin test (motors loose on the bench, jumpers optional)
You can do this before the jumper caps arrive.
- **No microstep jumpers is safe.** The TMC2208's MS1/MS2 inputs default low, giving **1/8 step**. Everything works; moves are just half the distance.
- Lay each motor on the bench with a strip of tape on the shaft as a flag. With GRBL and `$100=80`, a 40 mm move (`$J=G91 G21 X40 F1000`) turns the shaft **½ turn at 1/8** and **1 full turn at 1/16**. This is also how you prove the jumpers later.
- **A socket without clone jumpers:** it gets no step signal, so a motor on A only holds. To test the A **driver** now, put a temporary clone link in with the kit's female-female jumper wires (F6) once we've confirmed the block's pinout, or swap drivers between sockets (power off).
- Never swap motor plugs or drivers with power on.

### 5.1 Each axis, 10 mm moves (test sketch)
Put the gantry and head roughly in the middle by hand first. Switch on 24 V.

| Command | Expected | If wrong |
|---|---|---|
| `x+` | Gantry moves **right** 10 mm, **both ends together**. Only one end moves (the other holds and the gantry twists)? **Stop at once**: the A-clone jumpers are missing | Note the direction; we fix it later with `$3`. Gantry twists or buzzes: the two X motors are fighting. **Power off**, turn the X-front (A) plug around. Moves about **5 mm**? Missing M0/M1 jumpers (1/8 step) |
| `y+` | Pen head moves **away from you** 10 mm along the gantry | Note it |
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
- **It drops:** opening the port resets the Uno, and the drivers turn off for 1–2 s. Options, easiest to undo first:
  - A) Fit the 10 µF capacitor between the Uno's **RESET** and **GND** pins (+ leg to RESET). You must **remove it to re-flash**.
  - B) Your Uno has a **RESET-EN** solder pad pair (near the 16U2, labelled "RESET EN"/"RESET ON"). Cutting the thin trace between the pads stops auto-reset for good. A solder blob across them restores it for flashing. Do this only if A works and you want it permanent.
  - C) Put a jumper on the shield's **EN/GND** pins. The drivers then stay enabled whenever 24 V is on, even during a reset, so Z holds. Trade-off: GRBL can no longer switch the motors off, and during the reset the STEP pins float, so electrical noise could cause a stray step. Test it: home, connect and disconnect 10 times, and check the position afterwards.
  - D) Add a light spring or friction to the Z slide.
  - E) Live with it: the software will always re-home after connecting.
- Record what you see. The software design depends on it.

**Pass:** directions correct, three switches seen in `Pn:`, `$3` recorded, Z-drop behaviour recorded.

---

## Stage 6 — Homing, soft limits, first marks

1. Send `$22=1`, then `$H`. Z rises first, then the gantry (X) goes left and the head (Y) goes back, each touching its switch twice.
   - Axis runs away from its switch: **power off** (or send the reset byte with Ctrl-X in UGS), flip that axis's bit in `$23`.
   - `ALARM:8`: the switch is still pressed after pull-off. Raise `$27`, e.g. 2.0, or move the switch.
2. Home **5 times in a row** without a failure, then send `$20=1` (soft limits).
3. **Jog slowly to all four corners** at F1000 and watch the gantry cables for snags.
4. **Bed flatness check.** Put the pen in the clip now. Set Z0 at the bed centre with a sheet of paper as a feeler gauge. Then jog to the 4 corners of the A5 area and find where the paper just drags. Record the Z at each point. A spread **over 0.3 mm** will show up as skipped or heavy lines with a rigid holder: shim the bed or loosen and re-seat the plate screws.
5. **Calibration square:** plot a 100 mm square (we'll supply the G-code). Measure X and Y. New steps/mm = 80 × 100 / measured.

**Pass:** 5 clean homings, soft limits on, corners reachable, flatness and the square recorded.

---

## Stage 7 — Raspberry Pi (only after the machine works over the laptop)

The Pi is powered from its own **USB-C 5 V 3 A adapter** (the official Raspberry Pi 15 W supply, or one whose label says **5.1 V ⎓ 3 A**). Phone chargers that only list "PD" or "5 V 2 A" are not enough: the Pi 4 takes plain 5 V and shows under-voltage on weak supplies.

1. Plug the USB-C adapter into the Pi. Nothing goes on GPIO pins 2/4 (5 V).
2. SSH in: `vcgencmd get_throttled` must print `throttled=0x0`, at idle **and** after a 10-minute plot.
3. OLED: `i2cdetect -y 1` shows `3c`.
4. Move the Uno's USB cable from the laptop to the Pi. The Uno is now powered by the Pi.

**Two supplies: power-up and power-down order**
- **On:** Pi (USB-C) first, wait for it to boot, then the 24 V rocker switch.
- **Off:** 24 V rocker off first, then `sudo shutdown -h now` on the Pi (or the web page's shutdown, once it exists), then unplug USB-C. Pulling the Pi's power without a shutdown can corrupt the SD card.
- **If 24 V goes off while the Pi and Uno stay on**, GRBL can't tell. Its position counter is still running, but the motors have let go and the pen slide has dropped. **Always re-home after switching the 24 V supply back on.** The software will remind you.
- The case's back panel needs an opening for the USB-C cable (or a panel-mount USB-C extension).

**Pass:** throttled = 0x0 under load, OLED at 0x3C, Uno visible from the Pi.

---

## Record sheet

| Item | Value |
|---|---|
| Laptop COM port (Uno has a 16U2) | |
| Motor coil resistance X-back / X-front / Y / Z (Ω) | / / / |
| Shield capacitor voltage rating (all four) | 50 V |
| Shield pin map matches the 1.3 table? (Y/N, note any difference) | Y (4 Dec) |
| M2 jumpers removed (all 4)? / A-clone jumpers on X-STEP + X-DIR only? | / Y, X row (9 Dec photo) |
| Driver sense resistor (R100 / R110) | R100 |
| Driver that shorted the Uno's 5 V (5 Dec): socket / meter result / verdict | A / VIO–GND reads different from the 3 good drivers / faulty, replace |
| Driver with no holding torque (5 Dec): socket / test / verdict | Z / Vref 0.40 V, swapped with X: the fault followed the driver / faulty (probably from running at 1.3 V), replace. Two good drivers left (X, Y). |
| Supply at the shield (V) | |
| Pi USB-C adapter label (V / A) | |
| Vref as delivered (V) | 1.3 on all |
| Vref X / Y / Z / A (V) | 0.40 / 0.40 / 0.40 / (A driver faulty, awaiting replacement) |
| X-front (A) plug reversed? (Y/N) | |
| Measured travel X / Y / Z → `$130` / `$131` / `$132` (mm) | / / |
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
