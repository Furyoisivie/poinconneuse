#pragma once
// ============================================================
// motion_sim.h — acces a la mecanique simulee (prototype uniquement)
// ------------------------------------------------------------
// Utilise par io_sim.cpp pour declencher les fins de course simules.
// ============================================================

// Position mecanique reelle d'un axe, inconnue du programme avant la prise
// d'origine. Fin de course mini a 0.
long simPhysicalUm(int axis);
