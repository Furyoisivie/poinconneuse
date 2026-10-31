// Entrees simulees : fins de course d'apres la mecanique simulee.
#include "config.h"

#if SLAVE_SIMULATION

#include "io.h"
#include "motion_sim.h"

void ioInit() {
}

bool hwLimitMin(int axis) {
  return simPhysicalUm(axis) <= 0;
}

bool hwLimitMax(int axis) {
  return simPhysicalUm(axis) >= AXIS_MAX_UM[axis] + 2 * HOME_PULLOFF_UM;
}

bool hwEstop() {
  return false;  // pas d'arret d'urgence cable sur le prototype
}

#endif  // SLAVE_SIMULATION
