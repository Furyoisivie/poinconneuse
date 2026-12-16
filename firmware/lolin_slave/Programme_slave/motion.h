#pragma once
#include "config.h"
// ============================================================
// motion.h — couche mouvement (interface commune)
// ------------------------------------------------------------
// Un seul axe en mouvement a la fois.
// La cible et la position interne sont exprimees en PAS : un MOVE reclame
// un nombre de pas exact, sans double conversion um -> pas -> um -> pas qui
// perdait un pas (= 1,25 um a 800 pas/mm) a chaque petit deplacement et
// rendait la calibration camera erratique.
// Les fonctions ..Um restent dispo pour l'affichage (statut, logs).
// Vitesses en um/s (converties en pas/s a l'interieur).
// Implementations :
//   motion_sim.cpp     : simulation (prototype LOLIN, SLAVE_SIMULATION = 1)
//   motion_stepper.cpp : STEP/DIR du CNC Shield V3 (rampe trapezoidale)
// ============================================================

// Helpers partages (inline pour que tous les .cpp y aient acces sans doublon).
inline long umToSteps(long um) { return um * STEPS_PER_MM / 1000L; }
inline long stepsToUm(long steps) { return steps * 1000L / STEPS_PER_MM; }

enum MotionEvent {
  MOTION_NONE,
  MOTION_REACHED,  // cible atteinte, axe arrete
  MOTION_LIMIT,    // fin de course touche dans le sens du mouvement, axe arrete
};

void motionInit();

// Demarre un axe (dir = +1 / -1) et active les drivers. Sans cible, il
// tourne jusqu'a motionHalt(). `targetSteps` est une position absolue, en
// pas moteur. backlash : vers le moins, depasse la cible de BACKLASH_UM
// puis revient dessus (sans sortir de AXIS_MIN_UM).
void motionBegin(int axis, int dir, long speed, bool hasTarget, long targetSteps,
                 bool backlash = false);

// Arret immediat (vitesses assez basses pour ne pas perdre de pas).
void motionHalt();

// Arret immediat et drivers coupes (defaut : la position n'est plus tenue).
void motionDisable();

// Coupe uniquement EN (plus de maintien de couple -> silence, moins chaud).
// La position connue en pas est conservee ; le prochain motionBegin reveille
// les drivers. Appele apres chaque MOVE/JOG/HOME, comme le code d'origine.
void motionSleep();

bool motionActive();

// A appeler a chaque tour de boucle.
MotionEvent motionUpdate();

long motionPositionSteps(int axis);                  // position absolue en pas
long motionPositionUm(int axis);                     // la meme, convertie en um
void motionSetPositionSteps(int axis, long steps);   // recalage (prise d'origine)
