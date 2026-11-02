#pragma once
// ============================================================
// io.h — entrees materielles (fins de course, arret d'urgence)
// ------------------------------------------------------------
// Implementations :
//   io_sim.cpp : simulation (prototype LOLIN, SLAVE_SIMULATION = 1)
//   io_cncshield.cpp : fins de course mini du CNC Shield V3 (anti-rebond)
// ============================================================

void ioInit();
void ioUpdate();            // lecture des entrees, a chaque tour de boucle

bool hwLimitMin(int axis);  // fin de course mini de l'axe actionne
bool hwLimitMax(int axis);  // fin de course maxi de l'axe actionne
bool hwEstop();             // arret d'urgence enfonce
