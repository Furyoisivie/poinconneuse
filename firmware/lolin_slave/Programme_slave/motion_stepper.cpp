// Couche mouvement reelle : STEP/DIR des drivers du CNC Shield V3.
// Impulsions generees par l'interruption du Timer1 (ATmega328P) : leur
// cadence ne depend pas de la boucle principale (trames UART, calculs), qui
// pouvait retarder un pas puis repartir a pleine vitesse (bruit, pas perdus).
// Rampe trapezoidale reprise du code de reference (Poinconneuse_A, moteur.h).
#include "config.h"

#if !SLAVE_SIMULATION

#include <stdlib.h>

#include "io.h"
#include "motion.h"

// Timer1 en mode CTC, prediviseur 8 : 1 tick = 0,5 us a 16 MHz.
static const float TIMER_TICKS_PER_S = 2000000.0f;

// Partages avec l'interruption.
static volatile long axisSteps[AXIS_COUNT] = {0, 0};  // position connue, en pas
static volatile int8_t motionAxis = -1;               // -1 = aucun mouvement
static volatile int8_t motionDir = 0;                 // +1 / -1
static volatile bool motionHasTarget = false;
static volatile long stepsLeft = 0;                   // pas restants (avec cible)
static volatile bool segmentDone = false;             // cible du segment atteinte

// Rampe (pas/s), utilisee uniquement par l'interruption une fois lancee.
static float speedNow = 0.0f;
static float speedCruise = 0.0f;
static long decelSteps = 0;                           // debut de la deceleration sur stepsLeft
static uint16_t periodTicks = 0;                      // duree du pas en cours

// Rattrapage de jeu : segment de retour vers la cible apres le depassement.
static bool returnPending = false;
static long returnTargetSteps = 0;
static long returnSpeed = 0;

static uint16_t periodFor(float stepsPerS) {
  float ticks = TIMER_TICKS_PER_S / stepsPerS;
  return ticks > 65535.0f ? 65535 : (uint16_t)ticks;
}

static void timerStart(uint16_t ticks) {
  TCCR1A = 0;
  TCCR1B = 0;
  TCNT1 = 0;
  OCR1A = ticks;
  TIFR1 = _BV(OCF1A);
  TCCR1B = _BV(WGM12) | _BV(CS11);  // CTC, prediviseur 8
  TIMSK1 |= _BV(OCIE1A);
}

static void timerStop() {
  TIMSK1 &= ~_BV(OCIE1A);
  TCCR1B = 0;
}

// Vitesse du prochain pas selon la phase (acceleration / croisiere / deceleration).
static void updateSpeed() {
  bool decel = motionHasTarget && stepsLeft <= decelSteps;
  if (!decel && speedNow >= speedCruise) {
    return;  // croisiere : evite les divisions flottantes a chaque pas
  }
  float dt = (float)periodTicks / TIMER_TICKS_PER_S;  // duree du pas precedent (s)
  if (decel) {
    speedNow -= STEPPER_ACCEL * dt;
    if (speedNow < STEPPER_START_SPEED) speedNow = STEPPER_START_SPEED;
    if (speedNow > speedCruise) speedNow = speedCruise;
  } else {
    speedNow += STEPPER_ACCEL * dt;
    if (speedNow > speedCruise) speedNow = speedCruise;
  }
  periodTicks = periodFor(speedNow);
}

// Un pas par interruption : impulsion STEP (~5 us), comptage, prochaine periode.
ISR(TIMER1_COMPA_vect) {
  int8_t axis = motionAxis;
  if (axis < 0) {
    timerStop();
    return;
  }
  // DRV8825 exige t_WH(STEP) >= 1,9 us (A4988 : 1,0 us) -> 3 us + digitalWrite.
  digitalWrite(STEP_PIN[axis], HIGH);
  delayMicroseconds(3);
  digitalWrite(STEP_PIN[axis], LOW);
  axisSteps[axis] += motionDir;
  if (motionHasTarget && --stepsLeft <= 0) {
    timerStop();
    segmentDone = true;
    return;
  }
  updateSpeed();
  OCR1A = periodTicks;
}

static void startSegment(int axis, int dir, long speed, bool hasTarget, long targetSteps) {
  timerStop();
  long left = 0;
  if (hasTarget) {
    long delta = (targetSteps - axisSteps[axis]) * dir;  // timer arrete
    left = delta > 0 ? delta : 0;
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
    if (hasTarget && nd > left / 2) nd = left / 2;  // trajet court : profil triangulaire
    decelSteps = hasTarget ? nd : 0;
  }
  periodTicks = periodFor(speedNow);

  digitalWrite(DIR_PIN[axis], dir > 0 ? HIGH : LOW);
  motionDir = (int8_t)dir;
  motionHasTarget = hasTarget;
  stepsLeft = left;
  segmentDone = hasTarget && left == 0;
  motionAxis = (int8_t)axis;
  if (!segmentDone) {
    // Premier pas apres une periode complete : laisse au driver le temps
    // de prendre en compte DIR.
    timerStart(periodTicks);
  }
}

void motionInit() {
  pinMode(STEPPER_EN_PIN, OUTPUT);
  digitalWrite(STEPPER_EN_PIN, HIGH);  // drivers coupes jusqu'au premier mouvement
  for (int axis = 0; axis < AXIS_COUNT; axis++) {
    pinMode(STEP_PIN[axis], OUTPUT);
    pinMode(DIR_PIN[axis], OUTPUT);
    digitalWrite(STEP_PIN[axis], LOW);
  }
  timerStop();
}

void motionBegin(int axis, int dir, long speed, bool hasTarget, long targetSteps,
                 bool backlash) {
  motionHalt();
  digitalWrite(STEPPER_EN_PIN, LOW);

  long overshoot = targetSteps - umToSteps(BACKLASH_UM[axis]);
  long minSteps = umToSteps(AXIS_MIN_UM[axis]);
  if (overshoot < minSteps) overshoot = minSteps;  // reste dans la course
  if (backlash && hasTarget && dir < 0 && overshoot < targetSteps) {
    returnPending = true;
    returnTargetSteps = targetSteps;
    returnSpeed = speed;
    targetSteps = overshoot;
  }
  startSegment(axis, dir, speed, hasTarget, targetSteps);
}

void motionHalt() {
  timerStop();
  motionAxis = -1;
  motionDir = 0;
  segmentDone = false;
  returnPending = false;
}

void motionDisable() {
  motionHalt();
  digitalWrite(STEPPER_EN_PIN, HIGH);
}

void motionSleep() {
  // Coupe le maintien de couple sans toucher a la position : les bobines
  // ne sont plus parcourues par le courant haché PWM du driver -> silence.
  digitalWrite(STEPPER_EN_PIN, HIGH);
}

bool motionActive() {
  return motionAxis >= 0;
}

long motionPositionSteps(int axis) {
  noInterrupts();
  long steps = axisSteps[axis];
  interrupts();
  return steps;
}

long motionPositionUm(int axis) {
  return stepsToUm(motionPositionSteps(axis));
}

void motionSetPositionSteps(int axis, long steps) {
  noInterrupts();
  axisSteps[axis] = steps;
  interrupts();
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

  if (!segmentDone) {
    return MOTION_NONE;
  }
  if (returnPending) {
    returnPending = false;
    startSegment(axis, 1, returnSpeed, true, returnTargetSteps);
    return MOTION_NONE;
  }
  motionHalt();
  return MOTION_REACHED;
}

#endif  // !SLAVE_SIMULATION
