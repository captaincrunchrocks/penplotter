/*
  plotter_motor_test.ino  -  A5 pen plotter rev 2, build-time motor and switch tester
  ----------------------------------------------------------------------------------
  Runs on the Arduino Uno + CNC shield INSTEAD of GRBL, while you build and wire the
  machine. Flash GRBL afterwards (see FLASHING_GRBL.md); flashing either one replaces
  the other. This sketch never touches EEPROM, so GRBL's saved settings survive.

  Serial Monitor: 115200 baud, line ending "Newline".

  Commands (type, then Enter):
    x+  x-  y+  y-  z+  z-     move that axis 10 mm (+X right, +Y away from you, +Z up)
    x+25   y-2.5   z+5         move a given distance in mm (max 50 mm per command)
    s                          status: switches, microstepping, direction flips, $3 hint
    w                          watch the limit switches live (press Enter to stop)
    ix  iy  iz                 flip that axis's direction (prints the matching GRBL $3)
    m8  m16                    tell the sketch which microstepping the jumpers give
                               (no M0/M1 jumpers = 1/8, M0+M1 fitted = 1/16)
    on                         enable the drivers (default at start-up)
    off                        disable the drivers  - THE PEN SLIDE WILL DROP
    h  or  ?                   this help

  Any key + Enter during a move stops it at once.
  A move towards a pressed limit switch is refused, and a move towards home
  stops as soon as that switch closes.

  Safety: NEVER plug or unplug a motor, or remove a driver, with the 24 V supply on.
          No pen in the clip while testing.

  Pin map (CNC shield, GRBL 1.1 layout, checked against the commissioning plan):
    X STEP D2  Y STEP D3  Z STEP D4     X DIR D5  Y DIR D6  Z DIR D7
    EN D8 (active low, shared by all drivers)
    X limit D9   Y limit D10   Z limit D12 (shield pin "SpnEn")   D11 unused
    X is the gantry with two motors: the A socket clones X through the shield's A-clone
    jumpers, so the X-front motor moves with X. Without those jumpers it only holds.
*/

// ---------------------------------------------------------------- hardware
const uint8_t NUM_AXES = 3;
const char    AXIS_NAME[NUM_AXES] = {'X', 'Y', 'Z'};
const uint8_t STEP_PIN[NUM_AXES]  = {2, 3, 4};
const uint8_t DIR_PIN[NUM_AXES]   = {5, 6, 7};
const uint8_t LIMIT_PIN[NUM_AXES] = {9, 10, 12};
const uint8_t ENABLE_PIN = 8;

// Steps per mm at 1/16 microstepping (same values as grbl_settings.txt).
const float STEPS_PER_MM_16[NUM_AXES] = {80.0, 80.0, 50.93};

// Home direction of each axis: X homes right (+), Y homes front (-), Z homes up (+).
// (Switches moved 11 Dec 2026; before that X homed left (-) and Y back (+).)
const int8_t HOME_DIR[NUM_AXES] = {+1, -1, +1};

// Motion: deliberately slow so a mis-wired axis can't do damage.
const float MAX_SPEED_MM_S[NUM_AXES]   = {15.0, 15.0, 5.0};
const float START_SPEED_MM_S           = 2.0;
const float ACCEL_MM_S2                = 50.0;
const float MAX_MOVE_MM                = 50.0;

// ---------------------------------------------------------------- state
uint8_t microsteps = 16;                 // what the M0/M1 jumpers give
bool    dirInvert[NUM_AXES] = {false, false, false};
bool    driversOn = false;

// ---------------------------------------------------------------- helpers
float stepsPerMm(uint8_t axis) {
  return STEPS_PER_MM_16[axis] * microsteps / 16.0;
}

bool switchPressed(uint8_t axis) {
  // Switches are COM + NO to GND, with the internal pull-up: pressed reads LOW.
  return digitalRead(LIMIT_PIN[axis]) == LOW;
}

void setDrivers(bool on) {
  digitalWrite(ENABLE_PIN, on ? LOW : HIGH);
  driversOn = on;
}

// Wait a number of microseconds; works for long waits too (delayMicroseconds() tops out at 16383).
void waitMicros(unsigned long us) {
  unsigned long start = micros();
  while (micros() - start < us) { }
}

void printSwitches() {
  Serial.print(F("Switches: "));
  for (uint8_t a = 0; a < NUM_AXES; a++) {
    Serial.print(AXIS_NAME[a]);
    Serial.print(switchPressed(a) ? F("=PRESSED  ") : F("=open  "));
  }
  Serial.println();
}

uint8_t grblDirMask() {
  // GRBL $3: X = 1, Y = 2, Z = 4. Same convention as this sketch (see moveAxis).
  return (dirInvert[0] ? 1 : 0) | (dirInvert[1] ? 2 : 0) | (dirInvert[2] ? 4 : 0);
}

void printHelp() {
  Serial.println(F("Commands: x+ x- y+ y- z+ z- (10 mm) | x+25 etc. (max 50 mm) | s status | w watch switches"));
  Serial.println(F("          ix iy iz flip direction | m8 m16 microstepping | on | off (pen drops!) | h help"));
  Serial.println(F("Expected: x+ = head RIGHT, y+ = gantry AWAY from you (both ends together), z+ = pen slide UP"));
  Serial.println(F("Any key + Enter stops a move."));
}

void printStatus() {
  Serial.println(F("---- status ----"));
  Serial.print(F("Drivers: "));
  Serial.println(driversOn ? F("ON (holding)") : F("OFF (motors free, pen slide drops)"));
  Serial.print(F("Microstepping: 1/"));
  Serial.print(microsteps);
  Serial.print(F("   steps/mm X Y Z = "));
  for (uint8_t a = 0; a < NUM_AXES; a++) {
    Serial.print(stepsPerMm(a), 2);
    Serial.print(' ');
  }
  Serial.println();
  Serial.print(F("Direction flips: "));
  for (uint8_t a = 0; a < NUM_AXES; a++) {
    Serial.print(AXIS_NAME[a]);
    Serial.print(dirInvert[a] ? F("=flipped  ") : F("=normal  "));
  }
  Serial.println();
  Serial.print(F("GRBL setting to use later: $3="));
  Serial.println(grblDirMask());
  printSwitches();
}

// Move one axis by `mm` (signed). Returns the distance actually moved.
float moveAxis(uint8_t axis, float mm) {
  if (!driversOn) {
    Serial.println(F("Drivers are OFF. Type 'on' first."));
    return 0;
  }
  int8_t dir = (mm > 0) ? +1 : -1;
  bool towardsHome = (dir == HOME_DIR[axis]);

  if (towardsHome && switchPressed(axis)) {
    Serial.print(AXIS_NAME[axis]);
    Serial.println(F(" switch is pressed: refusing to move further towards home. Move the other way first."));
    return 0;
  }

  float spm = stepsPerMm(axis);
  long totalSteps = lround(fabs(mm) * spm);
  if (totalSteps == 0) return 0;

  // GRBL convention: positive move = DIR pin LOW, negative = HIGH; $3 inverts it.
  bool dirHigh = (dir < 0);
  if (dirInvert[axis]) dirHigh = !dirHigh;
  digitalWrite(DIR_PIN[axis], dirHigh ? HIGH : LOW);
  delayMicroseconds(20);  // direction setup time before the first step

  // Drop anything already typed so it isn't mistaken for a stop request.
  while (Serial.available()) Serial.read();

  float vMax = MAX_SPEED_MM_S[axis];
  long done = 0;
  const char *stopReason = NULL;

  for (; done < totalSteps; done++) {
    if (Serial.available()) { stopReason = "stopped by keypress"; break; }
    if (towardsHome && switchPressed(axis)) { stopReason = "stopped: limit switch closed"; break; }

    // Simple trapezoid: speed grows with the distance from whichever end is closer.
    long fromEnd = min(done, totalSteps - 1 - done);
    float v = sqrt(START_SPEED_MM_S * START_SPEED_MM_S + 2.0 * ACCEL_MM_S2 * (fromEnd / spm));
    if (v > vMax) v = vMax;
    unsigned long periodUs = (unsigned long)(1000000.0 / (v * spm));

    digitalWrite(STEP_PIN[axis], HIGH);
    delayMicroseconds(5);
    digitalWrite(STEP_PIN[axis], LOW);
    if (periodUs > 5) waitMicros(periodUs - 5);
  }

  float moved = dir * done / spm;
  Serial.print(AXIS_NAME[axis]);
  Serial.print(F(" moved "));
  Serial.print(moved, 2);
  Serial.print(F(" mm"));
  if (stopReason) {
    Serial.print(F("  ("));
    Serial.print(stopReason);
    Serial.print(')');
  }
  Serial.println();
  while (Serial.available()) Serial.read();
  return moved;
}

void watchSwitches() {
  Serial.println(F("Watching switches. Press each lever; press Enter to stop."));
  while (Serial.available()) Serial.read();
  bool last[NUM_AXES];
  for (uint8_t a = 0; a < NUM_AXES; a++) last[a] = !switchPressed(a);  // force a first print
  while (!Serial.available()) {
    bool changed = false;
    for (uint8_t a = 0; a < NUM_AXES; a++) {
      bool now = switchPressed(a);
      if (now != last[a]) { last[a] = now; changed = true; }
    }
    if (changed) printSwitches();
    delay(20);  // also acts as a simple debounce
  }
  while (Serial.available()) Serial.read();
  Serial.println(F("Stopped watching."));
}

int8_t axisIndex(char c) {
  switch (c) {
    case 'x': return 0;
    case 'y': return 1;
    case 'z': return 2;
    default:  return -1;
  }
}

void handleCommand(String cmd) {
  cmd.trim();
  cmd.toLowerCase();
  if (cmd.length() == 0) return;

  if (cmd == "h" || cmd == "?" || cmd == "help") { printHelp(); return; }
  if (cmd == "s") { printStatus(); return; }
  if (cmd == "w") { watchSwitches(); return; }
  if (cmd == "on") { setDrivers(true); Serial.println(F("Drivers ON.")); return; }
  if (cmd == "off") {
    setDrivers(false);
    Serial.println(F("Drivers OFF. Motors are free and the pen slide will drop."));
    return;
  }
  if (cmd == "m8" || cmd == "m16") {
    microsteps = (cmd == "m8") ? 8 : 16;
    Serial.print(F("Microstepping set to 1/"));
    Serial.println(microsteps);
    return;
  }
  if (cmd.length() == 2 && cmd[0] == 'i' && axisIndex(cmd[1]) >= 0) {
    uint8_t a = axisIndex(cmd[1]);
    dirInvert[a] = !dirInvert[a];
    Serial.print(AXIS_NAME[a]);
    Serial.print(dirInvert[a] ? F(" direction flipped.") : F(" direction normal."));
    Serial.print(F("  GRBL setting to use later: $3="));
    Serial.println(grblDirMask());
    return;
  }

  // Moves: x+  x-  x+25  y-2.5 ...
  int8_t a = axisIndex(cmd[0]);
  if (a >= 0 && cmd.length() >= 2 && (cmd[1] == '+' || cmd[1] == '-')) {
    float mm = 10.0;
    if (cmd.length() > 2) {
      mm = cmd.substring(2).toFloat();
      if (mm <= 0) { Serial.println(F("Distance must be a positive number, e.g. x+25")); return; }
    }
    if (mm > MAX_MOVE_MM) {
      Serial.print(F("Max "));
      Serial.print(MAX_MOVE_MM, 0);
      Serial.println(F(" mm per command."));
      return;
    }
    moveAxis(a, cmd[1] == '+' ? mm : -mm);
    return;
  }

  Serial.print(F("Unknown command: "));
  Serial.println(cmd);
  printHelp();
}

// ---------------------------------------------------------------- setup / loop
void setup() {
  for (uint8_t a = 0; a < NUM_AXES; a++) {
    pinMode(STEP_PIN[a], OUTPUT);
    digitalWrite(STEP_PIN[a], LOW);
    pinMode(DIR_PIN[a], OUTPUT);
    digitalWrite(DIR_PIN[a], LOW);
    pinMode(LIMIT_PIN[a], INPUT_PULLUP);
  }
  pinMode(ENABLE_PIN, OUTPUT);
  setDrivers(true);  // hold position straight away so the pen slide doesn't drop

  Serial.begin(115200);
  Serial.println();
  Serial.println(F("A5 pen plotter - motor and switch tester (not GRBL)"));
  Serial.println(F("Power OFF before touching any motor plug or driver. No pen in the clip."));
  printHelp();
  printStatus();
}

void loop() {
  static String line;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (line.length() > 0) {
        handleCommand(line);
        line = "";
      }
    } else if (line.length() < 32) {
      line += c;
    }
  }
}
