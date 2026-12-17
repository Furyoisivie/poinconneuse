// Couche mouvement simulee : aucun moteur n'est commande.
#include "config.h"

#if SLAVE_SIMULATION

#include <stdlib.h>

#include "io.h"
#include "motion.h"
#include "motion_sim.h"

static long axisPosSteps[AXIS_COUNT] = {0, 0}; // position connue, en pas (0 au demarrage)

static int8_t motionAxis = -1;                 // -1 = aucun mouvement
static int8_t motionDir = 0;                   // +1 / -1
static long motionSpeedUmPerS = 0;             // um/s (comme sur le hardware)
static long motionRemainder = 0;               // reste de speed*ms/1000, en um/1000
static bool motionHasTarget = false;
static long motionTargetSteps = 0;
static unsigned long lastMotionMs = 0;

// Position mecanique simulee au demarrage (arbitraire, loin des capteurs).
static long simPhysicalUmValue[AXIS_COUNT] = {30000L, 20000L};

long simPhysicalUm(int axis) {
  return simPhysicalUmValue[axis];
}

void motionInit() {
}

void motionBegin(int axis, int dir, long speed, bool hasTarget, long targetSteps,
                 bool backlash) {
  (void)backlash;  // pas de jeu mecanique en simulation
  motionAxis = (int8_t)axis;
  motionDir = (int8_t)dir;
  motionSpeedUmPerS = speed;
  motionHasTarget = hasTarget;
  motionTargetSteps = targetSteps;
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

void motionSleep() {
  // Rien a couper en simulation : pas de drivers physiques.
}

bool motionActive() {
  return motionAxis >= 0;
}

long motionPositionSteps(int axis) {
  return axisPosSteps[axis];
}

long motionPositionUm(int axis) {
  return stepsToUm(axisPosSteps[axis]);
}

void motionSetPositionSteps(int axis, long steps) {
  axisPosSteps[axis] = steps;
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

  // Avance la position en um simule, puis la reporte en pas (meme granularite
  // qu'en reel : un pas = 1,25 um a 800 pas/mm).
  int axis = motionAxis;
  long travel = motionSpeedUmPerS * (long)elapsed + motionRemainder;
  long stepUm = travel / 1000;
  motionRemainder = travel % 1000;
  bool reached = false;
  long currentUm = stepsToUm(axisPosSteps[axis]);
  long targetUm = stepsToUm(motionTargetSteps);
  if (motionHasTarget) {
    long remaining = labs(targetUm - currentUm);
    if (stepUm >= remaining) {
      stepUm = remaining;
      reached = true;
    }
  }
  currentUm += motionDir * stepUm;
  axisPosSteps[axis] = umToSteps(currentUm);
  simPhysicalUmValue[axis] += motionDir * stepUm;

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
