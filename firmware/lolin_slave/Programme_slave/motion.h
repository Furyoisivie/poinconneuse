#pragma once
// ============================================================
// motion.h — couche mouvement (interface commune)
// ------------------------------------------------------------
// Un seul axe en mouvement a la fois. Positions en um, vitesses en um/ms.
// Implementations :
//   motion_sim.cpp : simulation (prototype LOLIN, SLAVE_SIMULATION = 1)
//   a ecrire       : STEP/DIR des TMC2209 sur STM32 (rampes, timer)
// ============================================================

enum MotionEvent {
  MOTION_NONE,
  MOTION_REACHED,  // cible atteinte, axe arrete
  MOTION_LIMIT,    // fin de course touche dans le sens du mouvement
};

void motionInit();

// Demarre un axe (dir = +1 / -1). Sans cible, il tourne jusqu'a motionHalt().
void motionBegin(int axis, int dir, long speed, bool hasTarget, long target);

// Arret (sur le materiel : rampe de deceleration puis arret).
void motionHalt();

bool motionActive();

// A appeler a chaque tour de boucle.
MotionEvent motionUpdate();

long motionPosition(int axis);
void motionSetPosition(int axis, long um);  // recalage (prise d'origine)
