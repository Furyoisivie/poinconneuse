// Entrees reelles du CNC Shield V3 : fins de course mini X/Y (actifs a LOW),
// avec anti-rebond. Pas de fin de course maxi ni d'arret d'urgence cables.
#include "config.h"

#if !SLAVE_SIMULATION

#include "io.h"

struct LimitInput {
  bool stable;              // etat retenu (true = actionne)
  bool raw;                 // derniere lecture
  unsigned long changedUs;  // instant de la derniere variation de raw
};
static LimitInput limitMin[AXIS_COUNT];

void ioInit() {
  for (int axis = 0; axis < AXIS_COUNT; axis++) {
    pinMode(LIMIT_MIN_PIN[axis], INPUT_PULLUP);
    bool pressed = digitalRead(LIMIT_MIN_PIN[axis]) == LOW;
    limitMin[axis] = {pressed, pressed, micros()};
  }
}

// Un changement n'est retenu qu'apres LIMIT_DEBOUNCE_US sans nouvelle variation.
void ioUpdate() {
  unsigned long now = micros();
  for (int axis = 0; axis < AXIS_COUNT; axis++) {
    LimitInput& in = limitMin[axis];
    bool pressed = digitalRead(LIMIT_MIN_PIN[axis]) == LOW;
    if (pressed != in.raw) {
      in.raw = pressed;
      in.changedUs = now;
    } else if (pressed != in.stable && now - in.changedUs >= LIMIT_DEBOUNCE_US) {
      in.stable = pressed;
    }
  }
}

bool hwLimitMin(int axis) {
  return limitMin[axis].stable;
}

bool hwLimitMax(int axis) {
  (void)axis;
  return false;  // pas de fin de course maxi : course limitee par AXIS_MAX_UM
}

bool hwEstop() {
  return false;  // pas d'arret d'urgence cable sur le CNC Shield
}

#endif  // !SLAVE_SIMULATION
