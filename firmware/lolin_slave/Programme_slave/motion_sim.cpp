// Couche mouvement simulee : aucun moteur n'est commande.
#include "config.h"

#if SLAVE_SIMULATION

#include <stdlib.h>

#include "io.h"
#include "motion.h"
#include "motion_sim.h"

static long axisPos[AXIS_COUNT] = {0, 0};      // position connue, en um (0 au demarrage)

static int8_t motionAxis = -1;                 // -1 = aucun mouvement
static int8_t motionDir = 0;                   // +1 / -1
static long motionSpeed = 0;                   // um/s
static long motionRemainder = 0;               // reste de speed*ms/1000, en um/1000
static bool motionHasTarget = false;
static long motionTarget = 0;
static unsigned long lastMotionMs = 0;

// Position mecanique simulee au demarrage (arbitraire, loin des capteurs).
static long simPhysical[AXIS_COUNT] = {30000L, 20000L};

long simPhysicalUm(int axis) {
  return simPhysical[axis];
}

void motionInit() {
}

void motionBegin(int axis, int dir, long speed, bool hasTarget, long target,
                 bool backlash) {
  (void)backlash;  // pas de jeu mecanique en simulation
  motionAxis = (int8_t)axis;
  motionDir = (int8_t)dir;
  motionSpeed = speed;
  motionHasTarget = hasTarget;
  motionTarget = target;
  motionRemainder = 0;
  lastMotionMs = millis();
}

void motionHalt() {
  motionAxis = -1;
  motionDir = 0;
}

void motionDisable() {
  motionHalt();
}

bool motionActive() {
  return motionAxis >= 0;
}

long motionPosition(int axis) {
  return axisPos[axis];
}

void motionSetPosition(int axis, long um) {
  axisPos[axis] = um;
}

MotionEvent motionUpdate() {
  if (!motionActive()) {
    return MOTION_NONE;
  }
  unsigned long now = millis();
  unsigned long elapsed = now - lastMotionMs;
  if (elapsed == 0) {
    return MOTION_NONE;
  }
  lastMotionMs = now;
  if (elapsed > 50) {
    elapsed = 50;  // boucle bloquee : pas de grand saut de position
  }

  int axis = motionAxis;
  long travel = motionSpeed * (long)elapsed + motionRemainder;
  long step = travel / 1000;
  motionRemainder = travel % 1000;
  bool reached = false;
  if (motionHasTarget) {
    long remaining = labs(motionTarget - axisPos[axis]);
    if (step >= remaining) {
      step = remaining;
      reached = true;
    }
  }
  axisPos[axis] += motionDir * step;
  simPhysical[axis] += motionDir * step;

  if ((motionDir < 0 && hwLimitMin(axis)) || (motionDir > 0 && hwLimitMax(axis))) {
    motionHalt();
    return MOTION_LIMIT;
  }
  if (reached) {
    motionHalt();
    return MOTION_REACHED;
  }
  return MOTION_NONE;
}

#endif  // SLAVE_SIMULATION
