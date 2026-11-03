#pragma once
#include <Arduino.h>
#include "config.h"
#include "tempo.h"
#include "moteur.h"

// =====================================================================
//  HOMING D'UN AXE (sous-machine a etats), phases identiques a l'original :
//  approche rapide -> pause -> recul 3 mm -> pause -> approche lente
//  -> pause -> degagement jusqu'au relachement -> pause
//
//  homingLancer(...)   demarre
//  homingService()     a chaque tour de loop() ; true quand termine
// =====================================================================

struct Homing {
  uint8_t phase;          // 0 = inactif
  uint8_t stepPin;
  uint8_t dirPin;
  uint8_t endstopPin;
  int sensVersCapteur;
  int sensInverse;
  Tempo pause;
};

Homing homing = {0, 0, 0, 0, 0, 0, {0, 0, false}};

void homingLancer(uint8_t stepPin, uint8_t dirPin, uint8_t endstopPin, int sensVersCapteur, int sensInverse) {
  homing.stepPin         = stepPin;
  homing.dirPin          = dirPin;
  homing.endstopPin      = endstopPin;
  homing.sensVersCapteur = sensVersCapteur;
  homing.sensInverse     = sensInverse;
  tempoAnnuler(homing.pause);
  homing.phase           = 1;

  moteurLancer(stepPin, dirPin, sensVersCapteur, HOMING_MAX_PAS_RAPIDE, HOMING_DEMI_PERIODE_RAPIDE_US, endstopPin, ARRET_ENDSTOP_LOW);
}

bool homingService() {
  switch (homing.phase) {
    case 0:
      return true;

    case 1:   // Approche rapide jusqu'au capteur
      if (moteurLibre()) { tempoLancer(homing.pause, HOMING_PAUSE_MS); homing.phase = 2; }
      break;

    case 2:
      if (tempoEcoulee(homing.pause)) {
        moteurLancer(homing.stepPin, homing.dirPin, homing.sensInverse,
                     (long)(HOMING_RECUL_MM * PAS_PAR_MM), HOMING_DEMI_PERIODE_RECUL_US, 0, ARRET_AUCUN);
        homing.phase = 3;
      }
      break;

    case 3:   // Recul
      if (moteurLibre()) { tempoLancer(homing.pause, HOMING_PAUSE_MS); homing.phase = 4; }
      break;

    case 4:
      if (tempoEcoulee(homing.pause)) {
        moteurLancer(homing.stepPin, homing.dirPin, homing.sensVersCapteur,
                     (long)(HOMING_MAX_LENT_MM * PAS_PAR_MM), HOMING_DEMI_PERIODE_LENT_US, homing.endstopPin, ARRET_ENDSTOP_LOW);
        homing.phase = 5;
      }
      break;

    case 5:   // Approche lente
      if (moteurLibre()) { tempoLancer(homing.pause, HOMING_PAUSE_MS); homing.phase = 6; }
      break;

    case 6:
      if (tempoEcoulee(homing.pause)) {
        // Degagement jusqu'au relachement du capteur (borne, contrairement a l'original)
        moteurLancer(homing.stepPin, homing.dirPin, homing.sensInverse,
                     (long)(HOMING_MAX_DEGAGEMENT_MM * PAS_PAR_MM), HOMING_DEMI_PERIODE_DEGAGEMENT_US, homing.endstopPin, ARRET_ENDSTOP_HIGH);
        homing.phase = 7;
      }
      break;

    case 7:   // Degagement
      if (moteurLibre()) { tempoLancer(homing.pause, HOMING_PAUSE_MS); homing.phase = 8; }
      break;

    case 8:
      if (tempoEcoulee(homing.pause)) { homing.phase = 0; return true; }
      break;
  }
  return false;
}
