// =====================================================================
//  POINCONNEUSE PAPIER PHOTO - MODE MANUEL (jog grille au clavier)
//
//  Sketch autonome reprenant UNIQUEMENT la "sequence manuelle" du firmware
//  principal (Arduino_avec_alpha) : le jog de la grille avec les 5 boutons
//  du CNC Shield. Le reste (ESP32-CAM, calibration 3 cibles, sequence
//  matrice automatique) n'est pas embarque ici.
//
//  Deroulement :
//    1. INITIALISATION (~1 s)
//    2. HOMING X puis Y (reference machine)  -- desactivable ci-dessous
//    3. MODE MANUEL : deplacement libre sur la grille au clavier
//
//  --- BOUTONS (appui court < 1 s / appui long >= 1 s) ---
//    ABORT (A0)  : court -> colonne suivante (+Pas_X)   1er appui -> origine
//                  long  -> colonne precedente (-Pas_X)
//    Z-    (D11) : court -> ligne suivante (+Pas_Y)
//                  long  -> ligne precedente (-Pas_Y)
//    RESUME(A2)  : bascule poincon 2.5 <-> 2.0 mm (+/-20 mm en X)
//    HOMING(A1)  : court -> X += 0.02 mm     long (1-3 s) -> X -= 0.02 mm
//                  MAINTIEN >= 3 s -> relance un HOMING complet X/Y
//    CALIB (D13) : court -> Y += 0.02 mm     long -> Y -= 0.02 mm
//
//  Le pas des corrections fines (0.02 mm) est regle par
//  GRILLE_PAS_CORRECTION_MM dans config.h.
//
//  Sur le 1er oeil (colonne 1 / ligne 1) les corrections fines decalent
//  TOUTE la grille (origine) ; sur un autre oeil elles ne corrigent que
//  cet oeil. Les corrections vivent en RAM (voir carto.h) : elles ne sont
//  PAS ecrites en EEPROM pour ne pas ecraser la cartographie du firmware
//  principal.
//
//  Moniteur serie (115200) : "GETMAP" affiche la table courante, "CLEARMAP"
//  la remet a zero.
//
//  Fichiers (onglets) : config.h tempo.h moteur.h mouvements.h homing.h
//  affichage.h calibration.h carto.h grille.h
// =====================================================================

#include <LiquidCrystal_I2C.h>

#include "config.h"
#include "tempo.h"
#include "moteur.h"
#include "mouvements.h"
#include "homing.h"
#include "affichage.h"
#include "calibration.h"
#include "carto.h"
#include "grille.h"

// --- OPTION : homing au demarrage ---
//   1 = la machine fait son homing X/Y avant d'entrer en mode manuel
//       (a utiliser sur la machine equipee de ses fins de course).
//   0 = pas de homing (banc de test sans fins de course) : la position
//       courante est prise comme (0,0). /!\ risque de collision si le
//       chariot est loin de l'origine reelle.
#define FAIRE_HOMING 1

// --- Machine a etats du mode manuel ---
enum EtatM : uint8_t { M_INIT, M_HOMING, M_MANUEL };
EtatM   etatM  = M_INIT;
uint8_t etapeM = 0;
Tempo   tempoM = {0, 0, false};

// Entree en mode manuel : active les drivers + arme les boutons de la grille.
void demarrerManuel() {
  initGrille();
  afficherPoincon(grille.poincon25);
  updateLCD("MODE MANUEL");
  etapeM = 0;
  etatM  = M_MANUEL;
}

// Homing X puis Y (repris de la sequenceHoming du firmware principal).
void sequenceHomingManuel() {
  switch (etapeM) {
    case 0:
      moteurActiver(true);
      updateLCD("HOMING AXE X...");
      homingLancer(X_STEP, X_DIR, ENDSTOP_X, LOW, HIGH);
      etapeM = 1;
      break;

    case 1:
      if (homingService()) {
        fixerPositionX(0.0);
        deplacerVersX(HOMING_X_POSITION_APRES_MM);
        etapeM = 2;
      }
      break;

    case 2:
      if (mouvementTermine()) { tempoLancer(tempoM, HOMING_X_PAUSE_APRES_MS); etapeM = 3; }
      break;

    case 3:
      if (tempoEcoulee(tempoM)) {
        updateLCD("HOMING AXE Y...");
        homingLancer(Y_STEP, Y_DIR, ENDSTOP_Y, LOW, HIGH);
        etapeM = 4;
      }
      break;

    case 4:
      if (homingService()) {
        fixerPositionY(HOMING_Y_POSITION_CAPTEUR_MM);
        deplacerVersY(0.0);
        etapeM = 5;
      }
      break;

    case 5:
      if (mouvementTermine()) demarrerManuel();
      break;
  }
}

// Mode manuel : jog de la grille (repris de la sequenceGrille).
void sequenceManuel() {
  if (updateGrille()) {
    // Ligne 4 : correction en cours d'edition (O = origine sur le 1er oeil,
    // E = correction propre a l'oeil courant), en mm.
    int  idx     = cartoIndex(grille.colonne, grille.ligne);
    bool origine = (grille.colonne == 0 && grille.ligne == 0);
    char bx[8], by[8];
    dtostrf(origine ? cartoOrigineX : cartoOeilX_mm(idx), 5, 2, bx);
    dtostrf(origine ? cartoOrigineY : cartoOeilY_mm(idx), 5, 2, by);
    snprintf(line4Buf, sizeof(line4Buf), "%c X%s Y%s", origine ? 'O' : 'E', bx, by);

    afficherPoincon(grille.poincon25);

    char l[21];
    snprintf(l, sizeof(l), "MANUEL C%02d L%02d %s",
             grille.colonne + 1, grille.ligne + 1, grille.poincon25 ? "2.5" : "2.0");
    updateLCD(l);
  }
}

void setup() {
  moteurInit();

  Serial.begin(115200);
  affichageInit();
  cartoInit();          // carte a zero (RAM)

  updateLCD("INITIALISATION");
  tempoLancer(tempoM, DUREE_INIT_MS);
}

void loop() {
  // Services non bloquants, a chaque tour
  moteurService();      // fronts STEP
  mouvementService();   // enchainement des segments de la file
  cartoServiceUSB();    // commandes USB GETMAP / CLEARMAP

  // Machine a etats
  switch (etatM) {
    case M_INIT:
      if (tempoEcoulee(tempoM)) {
#if FAIRE_HOMING
        etapeM = 0;
        etatM  = M_HOMING;
#else
        fixerPositionX(0.0);
        fixerPositionY(0.0);
        demarrerManuel();
#endif
      }
      break;

    case M_HOMING:  sequenceHomingManuel(); break;

    case M_MANUEL:
      // Appui >= 3 s sur HOME (memorise par updateGrille dans
      // demandeHomingManuel) : on relance un homing complet des que la
      // machine est a l'arret, puis retour automatique au mode manuel.
      if (demandeHomingManuel && mouvementTermine()) {
        demandeHomingManuel = false;
        etapeM = 0;
        etatM  = M_HOMING;
        break;
      }
      sequenceManuel();
      break;
  }
}
