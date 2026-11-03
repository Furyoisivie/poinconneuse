#pragma once
#include <Arduino.h>
#include "config.h"
#include "tempo.h"
#include "boutons.h"
#include "moteur.h"
#include "mouvements.h"
#include "homing.h"
#include "affichage.h"
#include "liaison_esp.h"
#include "calibration.h"
#include "carto.h"
#include "grille.h"

// =====================================================================
//  MACHINE A ETATS PRINCIPALE
//  Chaque sequence est une fonction appelee a chaque tour de loop() ;
//  chaque "case" attend la fin de l'action precedente puis lance la suivante.
// =====================================================================

enum Etat : uint8_t { ETAT_INIT, ETAT_PRET, ETAT_HOMING, ETAT_POINCON, ETAT_MATRICE, ETAT_CIBLES, ETAT_GRILLE };

Etat    etat  = ETAT_INIT;
uint8_t etape = 0;                 // Sous-etape de la sequence en cours
Tempo   tempo = {0, 0, false};     // Temporisation generique des sequences

int  indexMatrice = 0;
bool isPoincon25  = true;          // true = 2.5mm (par défaut), false = 2.0mm

// true des qu'une procedure (init, homing, poincon, matrice, cibles) est en cours
bool procedureEnCours() {
  return etat != ETAT_PRET;
}

void changerEtat(Etat nouvel) {
  etat  = nouvel;
  etape = 0;
  // Procedure en cours -> tous les boutons sont bloques.
  // Retour au repos    -> deverrouillage + rearmement (un bouton encore
  //                       enfonce ne redeclenche pas).
  verrouillerBoutons(procedureEnCours());
  // Les demandes web eventuelles sont consommees ici : comme les boutons,
  // une commande recue pendant une procedure est ignoree.
  espHomingDemande = false;
  espCalibDemande  = false;
}

// ---------------------------------------------------------------------
//  HOMING (bouton HOME)
// ---------------------------------------------------------------------
void sequenceHoming() {
  switch (etape) {
    case 0:
      moteurActiver(true);
      updateLCD("HOMING AXE X...");
      homingLancer(X_STEP, X_DIR, ENDSTOP_X, LOW, HIGH);
      etape = 1;
      break;

    case 1:
      if (homingService()) {
        fixerPositionX(0.0);
        deplacerVersX(HOMING_X_POSITION_APRES_MM);
        etape = 2;
      }
      break;

    case 2:
      if (mouvementTermine()) { tempoLancer(tempo, HOMING_X_PAUSE_APRES_MS); etape = 3; }
      break;

    case 3:
      if (tempoEcoulee(tempo)) {
        updateLCD("HOMING AXE Y...");
        homingLancer(Y_STEP, Y_DIR, ENDSTOP_Y, LOW, HIGH);
        etape = 4;
      }
      break;

    case 4:
      if (homingService()) {
        fixerPositionY(HOMING_Y_POSITION_CAPTEUR_MM);
        deplacerVersY(0.0);
        etape = 5;
      }
      break;

    case 5:
      if (mouvementTermine()) {
        indexMatrice = 0;
        isPoincon25 = true;   // Réinitialisation au poinçon par défaut
        afficherPoincon(isPoincon25);

        moteurActiver(false);
        updateLCD("PRET");
        changerEtat(ETAT_PRET);
      }
      break;
  }
}

// ---------------------------------------------------------------------
//  CHANGEMENT DE POINÇON (bouton A2 / RESUME)
// ---------------------------------------------------------------------
void sequencePoincon() {
  switch (etape) {
    case 0:
      moteurActiver(true);
      if (isPoincon25) {
        updateLCD("POINCON 2.0mm...");   // Passage au poinçon 2.0mm (+20mm en X)
        deplacerVersX(cibleX + DECALAGE_POINCON_MM);
      } else {
        updateLCD("POINCON 2.5mm...");   // Retour au poinçon 2.5mm (-20mm en X)
        deplacerVersX(cibleX - DECALAGE_POINCON_MM);
      }
      etape = 1;
      break;

    case 1:
      if (mouvementTermine()) {
        isPoincon25 = !isPoincon25;
        afficherPoincon(isPoincon25);

        moteurActiver(false);
        updateLCD("PRET");
        changerEtat(ETAT_PRET);
      }
      break;
  }
}

// ---------------------------------------------------------------------
//  DEPLACEMENT MATRICE (bouton ABORT)
// ---------------------------------------------------------------------
void sequenceMatrice() {
  switch (etape) {
    case 0: {
      moteurActiver(true);

      float targetX, targetY;
      int col, lig;

      // Calcul de la position théorique pour le poinçon 2.5mm
      calculerPositionMatrice(indexMatrice, targetX, targetY, col, lig);

      // Prise en compte du décalage d'entraxe si on est sur le poinçon 2.0mm
      if (!isPoincon25) {
        targetX += DECALAGE_POINCON_MM;
      }

      char statusLCD[21];
      snprintf(statusLCD, sizeof(statusLCD), "OEIL %d/%d", indexMatrice + 1, TOTAL_POINTS);
      snprintf(line3Buf, sizeof(line3Buf), "Col:%2d/%d Lig:%2d/%d", col + 1, NB_COLONNES, lig + 1, NB_LIGNES);
      updateLCD(statusLCD);

      deplacerVersX(targetX);   // X puis Y, executes dans l'ordre par la file
      deplacerVersY(targetY);
      etape = 1;
      break;
    }

    case 1:
      if (mouvementTermine()) {
        indexMatrice++;
        if (indexMatrice >= TOTAL_POINTS) indexMatrice = 0;

        moteurActiver(false);
        changerEtat(ETAT_PRET);
      }
      break;
  }
}

// ---------------------------------------------------------------------
//  PROCEDURE 3 CIBLES (bouton SPINDIR)
// ---------------------------------------------------------------------
void sequenceCibles() {
  static float deltaX, deltaY1, deltaY2;
  static bool  okX, okY1, okY2;

  switch (etape) {
    // --- CIBLE 1 : Ligne Verticale ---
    case 0:
      moteurActiver(true);
      deltaX = deltaY1 = deltaY2 = 0.0f;
      okX = okY1 = okY2 = false;

      // Réinitialisation de l'état poinçon vers le poinçon par défaut pour la mesure
      isPoincon25 = true;

      updateLCD("CIBLE 1/3 (VERT.)");
      deplacerVersX(CIBLE1_X);
      deplacerVersY(CIBLE1_Y);
      etape = 1;
      break;

    case 1:
      if (mouvementTermine()) { tempoLancer(tempo, PAUSE_AVANT_MESURE_MS); etape = 2; }
      break;

    case 2:
      if (tempoEcoulee(tempo)) { lancerMesureESP("MODE_X", "DX:"); etape = 3; }
      break;

    case 3:
      if (mesureESPDisponible()) {
        okX = mesure.ok; deltaX = mesure.valeur;

        // --- CIBLE 2 : Ligne Horizontale 1 ---
        updateLCD("CIBLE 2/3 (HORIZ1)");
        deplacerVersX(CIBLE2_X);
        deplacerVersY(CIBLE2_Y);
        etape = 4;
      }
      break;

    case 4:
      if (mouvementTermine()) { tempoLancer(tempo, PAUSE_AVANT_MESURE_MS); etape = 5; }
      break;

    case 5:
      if (tempoEcoulee(tempo)) { lancerMesureESP("MODE_Y", "DY:"); etape = 6; }
      break;

    case 6:
      if (mesureESPDisponible()) {
        okY1 = mesure.ok; deltaY1 = mesure.valeur;

        // --- CIBLE 3 : Ligne Horizontale 2 ---
        updateLCD("CIBLE 3/3 (HORIZ2)");
        deplacerVersX(CIBLE3_X);
        deplacerVersY(CIBLE3_Y);
        etape = 7;
      }
      break;

    case 7:
      if (mouvementTermine()) { tempoLancer(tempo, PAUSE_AVANT_MESURE_MS); etape = 8; }
      break;

    case 8:
      if (tempoEcoulee(tempo)) { lancerMesureESP("MODE_Y", "DY:"); etape = 9; }
      break;

    case 9:
      if (mesureESPDisponible()) {
        okY2 = mesure.ok; deltaY2 = mesure.valeur;

        moteurActiver(false);
        enregistrerCalibration(deltaX, deltaY1, deltaY2, okX, okY1, okY2);
        changerEtat(ETAT_PRET);
      }
      break;
  }
}

// ---------------------------------------------------------------------
//  CONFIG GRILLE (bouton ABORT) : jog manuel de la grille (voir grille.h)
// ---------------------------------------------------------------------
void sequenceGrille() {
  if (etape == 0) {
    initGrille();               // reinitialise grille + boutons + active les drivers
    updateLCD("CONFIG GRILLE");
    etape = 1;
    return;
  }

  // Un deplacement vient d'etre lance : on rafraichit l'oeil courant a l'ecran.
  if (updateGrille()) {
    // Ligne 4 : correction en cours d'edition (O = origine sur le 1er oeil,
    // E = correction propre a l'oeil courant), en mm.
    int  idx     = cartoIndex(grille.colonne, grille.ligne);
    bool origine = (grille.colonne == 0 && grille.ligne == 0);
    char bx[8], by[8];
    dtostrf(origine ? cartoOrigineX : cartoOeilX_mm(idx), 5, 2, bx);
    dtostrf(origine ? cartoOrigineY : cartoOeilY_mm(idx), 5, 2, by);
    snprintf(line4Buf, sizeof(line4Buf), "%c X%s Y%s", origine ? 'O' : 'E', bx, by);

    char l[21];
    snprintf(l, sizeof(l), "GRILLE C%02d L%02d %s",
             grille.colonne + 1, grille.ligne + 1, grille.poincon25 ? "2.5" : "2.0");
    updateLCD(l);
  }
}

// ---------------------------------------------------------------------
//  DISPATCHER : a appeler a chaque tour de loop()
// ---------------------------------------------------------------------
void sequencesService() {
  // [DEBUG] Quand une demande de homing web est en attente, afficher l'etat
  // courant (0=INIT 1=PRET 2=HOMING 3=POINCON 4=MATRICE 5=CIBLES). Si != 1,
  // la commande HOME ne peut pas etre consommee. A retirer apres diagnostic.
  static bool homingVu = false;
  if (espHomingDemande && !homingVu) {
    Serial.print(F("[DBG] HOME en attente, etat courant = ")); Serial.println((int)etat);
    homingVu = true;
  }
  if (!espHomingDemande) homingVu = false;

  switch (etat) {
    case ETAT_INIT:
      if (tempoEcoulee(tempo)) {
        updateLCD("PRET");
        changerEtat(ETAT_PRET);
      }
      break;

    case ETAT_PRET:
      // Seul etat ou un appui (bouton physique ou commande web) est pris en
      // compte. boutonsService() ignore deja les boutons pendant une procedure ;
      // changerEtat() reinitialise les demandes web pour le meme effet.
      if      (boutonPresse(B_CIBLES))  changerEtat(ETAT_CIBLES);
      else if (boutonPresse(B_POINCON)) changerEtat(ETAT_POINCON);
      else if (boutonPresse(B_MATRICE)) changerEtat(ETAT_GRILLE);   // ABORT -> config grille
      else if (boutonPresse(B_HOME))    changerEtat(ETAT_HOMING);
      else if (espCalibDemande)         changerEtat(ETAT_CIBLES);
      else if (espHomingDemande)        changerEtat(ETAT_HOMING);
      break;

    case ETAT_HOMING:  sequenceHoming();  break;
    case ETAT_POINCON: sequencePoincon(); break;
    case ETAT_MATRICE: sequenceMatrice(); break;
    case ETAT_CIBLES:  sequenceCibles();  break;
    case ETAT_GRILLE:  sequenceGrille();  break;
  }
}
