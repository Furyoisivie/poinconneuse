#pragma once
// ============================================================
// motion.h — couche mouvement (interface commune)
// ------------------------------------------------------------
// Un seul axe en mouvement a la fois. Positions en um, vitesses en um/s.
// Implementations :
//   motion_sim.cpp     : simulation (prototype LOLIN, SLAVE_SIMULATION = 1)
//   motion_stepper.cpp : STEP/DIR du CNC Shield V3 (rampe trapezoidale)
// ============================================================

enum MotionEvent {
  MOTION_NONE,
  MOTION_REACHED,  // cible atteinte, axe arrete
  MOTION_LIMIT,    // fin de course touche dans le sens du mouvement, axe arrete
};

void motionInit();

// Demarre un axe (dir = +1 / -1) et active les drivers. Sans cible, il
// tourne jusqu'a motionHalt(). backlash : vers le moins, depasse la cible de
// BACKLASH_UM puis revient dessus (sans sortir de AXIS_MIN_UM).
void motionBegin(int axis, int dir, long speed, bool hasTarget, long target,
                 bool backlash = false);

// Arret immediat (vitesses assez basses pour ne pas perdre de pas).
void motionHalt();

// Arret immediat et drivers coupes (defaut : la position n'est plus tenue).
void motionDisable();

bool motionActive();

// A appeler a chaque tour de boucle.
MotionEvent motionUpdate();

long motionPosition(int axis);
void motionSetPosition(int axis, long um);  // recalage (prise d'origine)
