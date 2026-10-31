#pragma once
// ============================================================
// io.h — entrees materielles (fins de course, arret d'urgence)
// ------------------------------------------------------------
// Implementations :
//   io_sim.cpp : simulation (prototype LOLIN, SLAVE_SIMULATION = 1)
//   a ecrire   : lecture des broches sur la carte STM32 (anti-rebond),
//                puis acquisition des capteurs.
// ============================================================

void ioInit();

bool hwLimitMin(int axis);  // fin de course mini de l'axe actionne
bool hwLimitMax(int axis);  // fin de course maxi de l'axe actionne
bool hwEstop();             // arret d'urgence enfonce
