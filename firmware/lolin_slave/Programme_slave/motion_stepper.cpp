// Couche mouvement reelle : STEP/DIR des drivers du CNC Shield V3.
// Impulsions cadencees par micros() a chaque tour de boucle, rampe
// trapezoidale reprise du code de reference (Poinconneuse_A, moteur.h).
#include "config.h"

#if !SLAVE_SIMULATION

#include <stdlib.h>

#include "io.h"
#include "motion.h"

static long axisSteps[AXIS_COUNT] = {0, 0};    // position connue, en pas

static int8_t motionAxis = -1;                 // -1 = aucun mouvement
static int8_t motionDir = 0;                   // +1 / -1
static bool motionHasTarget = false;
static long stepsLeft = 0;                     // pas restants (avec cible)
static bool stepHigh = false;
static unsigned long halfPeriodUs = 0;
static unsigned long lastEdgeUs = 0;

// Rampe (pas/s)
static float speedNow = 0.0f;
static float speedCruise = 0.0f;
static long decelSteps = 0;                    // debut de la deceleration sur stepsLeft

// Rattrapage de jeu : segment de retour vers la cible apres le depassement.
static bool returnPending = false;
static long returnTargetUm = 0;
static long returnSpeed = 0;

static long umToSteps(long um) {
  return um * STEPS_PER_MM / 1000L;
}

static long stepsToUm(long steps) {
  return steps * 1000L / STEPS_PER_MM;
}

static unsigned long halfPeriodFor(float stepsPerS) {
  return (unsigned long)(500000.0f / stepsPerS);
}

static void startSegment(int axis, int dir, long speed, bool hasTarget, long target) {
  motionAxis = (int8_t)axis;
  motionDir = (int8_t)dir;
  motionHasTarget = hasTarget;
  stepsLeft = 0;
  if (hasTarget) {
    long delta = (umToSteps(target) - axisSteps[axis]) * dir;
    stepsLeft = delta > 0 ? delta : 0;
  }

  speedCruise = (float)speed * (float)STEPS_PER_MM / 1000.0f;
  if (speedCruise <= STEPPER_START_SPEED) {
    // Deja assez lent : aucune rampe (phases lentes de la prise d'origine).
    speedNow = speedCruise;
    decelSteps = 0;
  } else {
    speedNow = STEPPER_START_SPEED;
    // Pas pour decelerer de la croisiere au demarrage : (v2^2 - v1^2) / (2a).
    // Sans cible (jog sans origine), pas de deceleration : arret par motionHalt().
    long nd = (long)((speedCruise * speedCruise - STEPPER_START_SPEED * STEPPER_START_SPEED) /
                     (2.0f * STEPPER_ACCEL));
    if (hasTarget && nd > stepsLeft / 2) nd = stepsLeft / 2;  // trajet court : profil triangulaire
    decelSteps = hasTarget ? nd : 0;
  }
  halfPeriodUs = halfPeriodFor(speedNow);

  digitalWrite(DIR_PIN[axis], dir > 0 ? HIGH : LOW);
  digitalWrite(STEP_PIN[axis], LOW);
  stepHigh = false;
  lastEdgeUs = micros();
}

// Vitesse du prochain pas selon la phase (acceleration / croisiere / deceleration).
static void updateSpeed() {
  float dt = 2.0f * (float)halfPeriodUs * 1e-6f;  // duree du pas precedent (s)
  if (motionHasTarget && stepsLeft <= decelSteps) {
    speedNow -= STEPPER_ACCEL * dt;
    if (speedNow < STEPPER_START_SPEED) speedNow = STEPPER_START_SPEED;
    if (speedNow > speedCruise) speedNow = speedCruise;
  } else if (speedNow < speedCruise) {
    speedNow += STEPPER_ACCEL * dt;
    if (speedNow > speedCruise) speedNow = speedCruise;
  }
  halfPeriodUs = halfPeriodFor(speedNow);
}

void motionInit() {
  pinMode(STEPPER_EN_PIN, OUTPUT);
  digitalWrite(STEPPER_EN_PIN, HIGH);  // drivers coupes jusqu'au premier mouvement
  for (int axis = 0; axis < AXIS_COUNT; axis++) {
    pinMode(STEP_PIN[axis], OUTPUT);
    pinMode(DIR_PIN[axis], OUTPUT);
    digitalWrite(STEP_PIN[axis], LOW);
  }
}

void motionBegin(int axis, int dir, long speed, bool hasTarget, long target,
                 bool backlash) {
  motionHalt();
  digitalWrite(STEPPER_EN_PIN, LOW);

  long overshoot = target - BACKLASH_UM[axis];
  if (overshoot < AXIS_MIN_UM[axis]) overshoot = AXIS_MIN_UM[axis];  // reste dans la course
  if (backlash && hasTarget && dir < 0 && overshoot < target) {
    returnPending = true;
    returnTargetUm = target;
    returnSpeed = speed;
    target = overshoot;
  }
  startSegment(axis, dir, speed, hasTarget, target);
}

void motionHalt() {
  if (motionAxis >= 0) {
    digitalWrite(STEP_PIN[motionAxis], LOW);
  }
  motionAxis = -1;
  motionDir = 0;
  stepHigh = false;
  returnPending = false;
}

void motionDisable() {
  motionHalt();
  digitalWrite(STEPPER_EN_PIN, HIGH);
}

bool motionActive() {
  return motionAxis >= 0;
}

long motionPosition(int axis) {
  return stepsToUm(axisSteps[axis]);
}

void motionSetPosition(int axis, long um) {
  axisSteps[axis] = umToSteps(um);
}

MotionEvent motionUpdate() {
  if (!motionActive()) {
    return MOTION_NONE;
  }
  int axis = motionAxis;

  // Fin de course dans le sens du mouvement, a chaque tour de boucle.
  if ((motionDir < 0 && hwLimitMin(axis)) || (motionDir > 0 && hwLimitMax(axis))) {
    motionHalt();
    return MOTION_LIMIT;
  }

  unsigned long now = micros();
  if (now - lastEdgeUs < halfPeriodUs) {
    return MOTION_NONE;
  }
  lastEdgeUs = now;

  if (stepHigh) {
    digitalWrite(STEP_PIN[axis], LOW);
    stepHigh = false;
    return MOTION_NONE;
  }

  if (motionHasTarget && stepsLeft <= 0) {
    if (returnPending) {
      returnPending = false;
      startSegment(axis, 1, returnSpeed, true, returnTargetUm);
      return MOTION_NONE;
    }
    motionHalt();
    return MOTION_REACHED;
  }

  updateSpeed();
  // Le driver avance sur le front montant : la position est comptee ici.
  digitalWrite(STEP_PIN[axis], HIGH);
  stepHigh = true;
  axisSteps[axis] += motionDir;
  if (motionHasTarget) {
    stepsLeft--;
  }
  return MOTION_NONE;
}

#endif  // !SLAVE_SIMULATION
