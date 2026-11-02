#pragma once
#include <Arduino.h>
#include <math.h>
#include "config.h"
#include "moteur.h"       // moteurActiver()
#include "mouvements.h"   // deplacerVersX/Y, mouvementTermine(), cibleX/cibleY
#include "calibration.h"  // correctionDX / correctionDY (delta camera)
#include "carto.h"        // origine + table de corrections par oeil

// =====================================================================
//  PARCOURS DE GRILLE (jog manuel, non bloquant)
//
//  La grille est definie par X_START, Y_START, PAS_X, PAS_Y (config.h) et
//  tournee de GRILLE_ANGLE_RAD dans le sens horaire autour de son origine.
//  La position d'un oeil (col, lig) est toujours RECALCULEE a partir des
//  indices : aucun deplacement relatif cumule -> pas de derive d'arrondi.
//
//  5 boutons (appui court < 1 s / appui long >= 1 s, detectes via millis) :
//    ABORT (A0) : court  -> colonne suivante (+Pas_X)   1er appui -> origine
//                 long   -> colonne precedente (-Pas_X)
//    Z-    (D11): court  -> ligne suivante (+Pas_Y)
//                 long   -> ligne precedente (-Pas_Y)
//    RESUME(A2) : bascule poincon 2.5 <-> 2.0 mm (+/-20 mm en X)
//    HOMING(A1) : court        -> X += GRILLE_PAS_CORRECTION_MM
//                 long (1-3 s)  -> X -= GRILLE_PAS_CORRECTION_MM
//                 tres long >=3s-> HOMING complet X/Y (demandeHomingManuel)
//    CALIB (D13): court  -> Y += GRILLE_PAS_CORRECTION_MM   long -> Y -= ...
//
//  Les corrections fines HOMING/CALIB alimentent la cartographie (carto.h) :
//    - sur le 1er oeil (col 0, lig 0) -> elles decalent l'ORIGINE (toute la
//      grille), pour partir d'une origine plus proche du reel ;
//    - sur tout autre oeil -> elles corrigent CET oeil uniquement.
//
//  initGrille()    a appeler dans setup()
//  updateGrille()  a appeler a chaque tour de loop()
//
//  Les deplacements reutilisent deplacerVersX/deplacerVersY (file de segments).
//  Les nouveaux appuis ne sont pris en compte qu'a l'arret (mouvementTermine)
//  pour ne pas saturer la file (4 segments max).
// =====================================================================

// ---------------------------------------------------------------------
//  DETECTION D'APPUI COURT / LONG (non bloquante, anti-rebond)
// ---------------------------------------------------------------------
enum EvenementBouton : uint8_t { EVT_AUCUN, EVT_COURT, EVT_LONG, EVT_TRES_LONG };

struct BoutonGrille {
  uint8_t       pin;
  bool          niveauStable;   // true = enfonce (LOW), apres anti-rebond
  bool          dernierLu;      // derniere lecture brute
  unsigned long tChangement;    // date du dernier changement brut
  bool          enfonce;        // appui en cours (debounced)
  unsigned long tAppui;         // date du front d'appui
  bool          longEmis;       // l'evenement long a deja ete emis pour cet appui
};

void initBoutonGrille(BoutonGrille &b, uint8_t pin) {
  b.pin = pin;
  pinMode(pin, INPUT_PULLUP);
  bool lu        = (digitalRead(pin) == LOW);
  b.niveauStable = lu;
  b.dernierLu    = lu;
  b.tChangement  = millis();
  b.enfonce      = false;
  b.tAppui       = 0;
  b.longEmis     = false;
}

// Retourne EVT_LONG des que le seuil est atteint (retour immediat), sinon
// EVT_COURT au relachement si le long n'a pas ete emis.
EvenementBouton lireBoutonGrille(BoutonGrille &b) {
  EvenementBouton evt = EVT_AUCUN;
  bool lu = (digitalRead(b.pin) == LOW);   // enfonce = LOW (INPUT_PULLUP)

  if (lu != b.dernierLu) {
    b.dernierLu   = lu;
    b.tChangement = millis();
  }

  if ((millis() - b.tChangement) >= ANTI_REBOND_MS && lu != b.niveauStable) {
    b.niveauStable = lu;
    if (lu) {                       // front d'appui
      b.enfonce  = true;
      b.tAppui   = millis();
      b.longEmis = false;
    } else {                        // relachement
      if (b.enfonce && !b.longEmis) evt = EVT_COURT;
      b.enfonce = false;
    }
  }

  // Appui long : emis une seule fois, des le franchissement du seuil
  if (b.enfonce && !b.longEmis && (millis() - b.tAppui) >= GRILLE_SEUIL_LONG_MS) {
    b.longEmis = true;
    evt = EVT_LONG;
  }

  return evt;
}

// Variante 3 NIVEAUX pour le bouton HOME :
//   - relachement < GRILLE_SEUIL_LONG_MS (1 s)                 -> EVT_COURT
//   - relachement entre 1 s et GRILLE_SEUIL_TRES_LONG_MS (3 s) -> EVT_LONG
//   - maintien >= GRILLE_SEUIL_TRES_LONG_MS (3 s)              -> EVT_TRES_LONG
// Difference avec lireBoutonGrille : COURT/LONG est decide au RELACHEMENT (pas
// des 1 s). Ainsi, viser le homing 3 s ne declenche PAS la correction fine
// X -= 0.02 (donc aucune modif de carto) tant qu'on garde le doigt appuye.
EvenementBouton lireBoutonGrille3(BoutonGrille &b) {
  EvenementBouton evt = EVT_AUCUN;
  bool lu = (digitalRead(b.pin) == LOW);   // enfonce = LOW (INPUT_PULLUP)

  if (lu != b.dernierLu) {
    b.dernierLu   = lu;
    b.tChangement = millis();
  }

  if ((millis() - b.tChangement) >= ANTI_REBOND_MS && lu != b.niveauStable) {
    b.niveauStable = lu;
    if (lu) {                       // front d'appui
      b.enfonce  = true;
      b.tAppui   = millis();
      b.longEmis = false;           // ici = "evenement deja emis pendant le maintien"
    } else {                        // relachement : on tranche COURT vs LONG
      if (b.enfonce && !b.longEmis) {
        unsigned long duree = millis() - b.tAppui;
        evt = (duree >= GRILLE_SEUIL_LONG_MS) ? EVT_LONG : EVT_COURT;
      }
      b.enfonce = false;
    }
  }

  // Maintien >= 3 s : homing, emis une seule fois ; le relachement ne fera rien.
  if (b.enfonce && !b.longEmis && (millis() - b.tAppui) >= GRILLE_SEUIL_TRES_LONG_MS) {
    b.longEmis = true;
    evt = EVT_TRES_LONG;
  }

  return evt;
}

// ---------------------------------------------------------------------
//  ETAT DE LA GRILLE
// ---------------------------------------------------------------------
struct EtatGrille {
  int   colonne, ligne;           // indices courants (0..NB_COLONNES/LIGNES-1)
  int   colonnePrec, lignePrec;   // indices precedents (memoire)
  float oeilX, oeilY;             // position courante commandee (mm)
  float oeilPrecX, oeilPrecY;     // position precedente (mm)
  bool  poincon25;                // true = poincon 2.5 mm ; false = 2.0 mm
  bool  placee;                   // true apres le 1er placement sur la grille
};

EtatGrille   grille;
BoutonGrille btnAbort, btnResume, btnZmoins, btnHoming, btnCalib;

// Mise a true par un appui >= 3 s sur HOME ; consommee par la machine a etats
// du .ino (qui relance alors un homing complet). Cf. updateGrille().
bool demandeHomingManuel = false;

// ---------------------------------------------------------------------
//  ROTATION ET CALCUL DE POSITION
// ---------------------------------------------------------------------
// Rotation HORAIRE d'angle GRILLE_ANGLE_RAD d'un offset (dx, dy).
void appliquerRotation(float dx, float dy, float &rx, float &ry) {
  float c = cosf(GRILLE_ANGLE_RAD);
  float s = sinf(GRILLE_ANGLE_RAD);
  rx =  dx * c + dy * s;   // sens horaire
  ry = -dx * s + dy * c;
}

// Position absolue (mm) de l'oeil (col, lig). Toujours recalculee depuis les
// indices : theorique + rotation + offset poincon, puis les corrections
//   - correctionDX/DY : delta camera (0 en mode manuel)
//   - cartoOrigine     : nudge fait sur le 1er oeil (decale toute la grille)
//   - cartoTable[idx]  : nudge propre a cet oeil (cartographie des vis)
void positionOeil(int col, int lig, float &X, float &Y) {
  float dx = (float)col * PAS_X;
  float dy = (float)lig * PAS_Y;

  float rx, ry;
  appliquerRotation(dx, dy, rx, ry);

  int   idx     = cartoIndex(col, lig);
  float poincon = grille.poincon25 ? 0.0f : DECALAGE_POINCON_MM;

  X = X_START + rx + poincon + correctionDX + cartoOrigineX + cartoOeilX_mm(idx);
  Y = Y_START + ry           + correctionDY + cartoOrigineY + cartoOeilY_mm(idx);
}

// Deplace la machine vers l'oeil (colonne, ligne) courant.
void allerVersOeilCourant() {
  float X, Y;
  positionOeil(grille.colonne, grille.ligne, X, Y);

  grille.oeilPrecX = grille.oeilX;
  grille.oeilPrecY = grille.oeilY;
  grille.oeilX     = X;
  grille.oeilY     = Y;

  deplacerVersX(X);   // X puis Y (meme ordre que la sequence matrice)
  deplacerVersY(Y);
}

// Place la machine sur l'origine de la grille (col 0, lig 0) au 1er appui.
static bool placerSiBesoin() {
  if (grille.placee) return false;
  grille.colonne = 0;
  grille.ligne   = 0;
  grille.placee  = true;
  allerVersOeilCourant();
  return true;
}

// ---------------------------------------------------------------------
//  HANDLERS DE BOUTONS
// ---------------------------------------------------------------------

// ABORT : navigation en colonne
void gererBoutonAbort(EvenementBouton e) {
  if (e == EVT_COURT) {
    if (placerSiBesoin()) return;                 // 1er appui -> origine
    if (grille.colonne < NB_COLONNES - 1) {
      grille.colonnePrec = grille.colonne;
      grille.colonne++;
      allerVersOeilCourant();
    }
  } else if (e == EVT_LONG) {
    if (grille.placee && grille.colonne > 0) {    // pas avant la 1ere colonne
      grille.colonnePrec = grille.colonne;
      grille.colonne--;
      allerVersOeilCourant();
    }
  }
}

// Z- : navigation en ligne (colonne inchangee)
void gererBoutonZMinus(EvenementBouton e) {
  if (e == EVT_COURT) {
    if (placerSiBesoin()) return;
    if (grille.ligne < NB_LIGNES - 1) {
      grille.lignePrec = grille.ligne;
      grille.ligne++;
      allerVersOeilCourant();
    }
  } else if (e == EVT_LONG) {
    if (grille.placee && grille.ligne > 0) {      // pas avant la 1ere ligne
      grille.lignePrec = grille.ligne;
      grille.ligne--;
      allerVersOeilCourant();
    }
  }
}

// RESUME : bascule de poincon (+/-20 mm en X). Court ou long = une bascule.
void gererBoutonResume(EvenementBouton e) {
  if (e == EVT_AUCUN) return;
  grille.poincon25 = !grille.poincon25;
  if (grille.placee) {
    allerVersOeilCourant();   // recalcul avec le nouvel offset -> +/-20 mm
  } else {
    // Pas encore sur la grille : deplacement relatif (comme l'ancienne sequence)
    float d = grille.poincon25 ? -DECALAGE_POINCON_MM : DECALAGE_POINCON_MM;
    deplacerVersX(cibleX + d);
  }
}

// true si l'oeil courant est le 1er (origine de la grille)
static bool surOrigine() {
  return grille.colonne == 0 && grille.ligne == 0;
}

// HOMING : correction fine en X (1er oeil -> origine, sinon -> cet oeil)
void gererBoutonHoming(EvenementBouton e) {
  int sens = (e == EVT_COURT) ? +1 : (e == EVT_LONG) ? -1 : 0;
  if (sens == 0) return;
  if (!grille.placee) { deplacerVersX(cibleX + sens * GRILLE_PAS_CORRECTION_MM); return; }

  if (surOrigine()) cartoNudgeOrigine(sens * GRILLE_PAS_CORRECTION_MM, 0.0f);
  else              cartoNudgeOeilX(cartoIndex(grille.colonne, grille.ligne), sens);
  allerVersOeilCourant();
}

// CALIBRATION : correction fine en Y (1er oeil -> origine, sinon -> cet oeil)
void gererBoutonCalibration(EvenementBouton e) {
  int sens = (e == EVT_COURT) ? +1 : (e == EVT_LONG) ? -1 : 0;
  if (sens == 0) return;
  if (!grille.placee) { deplacerVersY(cibleY + sens * GRILLE_PAS_CORRECTION_MM); return; }

  if (surOrigine()) cartoNudgeOrigine(0.0f, sens * GRILLE_PAS_CORRECTION_MM);
  else              cartoNudgeOeilY(cartoIndex(grille.colonne, grille.ligne), sens);
  allerVersOeilCourant();
}

// ---------------------------------------------------------------------
//  API
// ---------------------------------------------------------------------
void initGrille() {
  grille.colonne     = 0;
  grille.ligne       = 0;
  grille.colonnePrec = 0;
  grille.lignePrec   = 0;
  grille.oeilX       = X_START;
  grille.oeilY       = Y_START;
  grille.oeilPrecX   = X_START;
  grille.oeilPrecY   = Y_START;
  grille.poincon25   = true;
  grille.placee      = false;
  // Corrections (origine + table par oeil) : NON remises a zero ici (gerees
  // par carto.h). En mode manuel elles vivent en RAM (chargees par cartoInit).

  initBoutonGrille(btnAbort,  BTN_ABORT);
  initBoutonGrille(btnResume, BTN_POINCON);
  initBoutonGrille(btnZmoins, BTN_ZMOINS);
  initBoutonGrille(btnHoming, BTN_HOME);
  initBoutonGrille(btnCalib,  BTN_SPINDIR);

  moteurActiver(true);   // drivers actifs : maintien de position entre les poincons
}

// Retourne true si un evenement a ete traite (utile pour rafraichir l'affichage).
bool updateGrille() {
  // 1. Detection des evenements a chaque tour (non bloquant, timers a jour)
  EvenementBouton eAbort  = lireBoutonGrille(btnAbort);
  EvenementBouton eZmoins = lireBoutonGrille(btnZmoins);
  EvenementBouton eResume = lireBoutonGrille(btnResume);
  EvenementBouton eHoming = lireBoutonGrille3(btnHoming);   // HOME : 3 niveaux
  EvenementBouton eCalib  = lireBoutonGrille(btnCalib);

  // 1bis. Appui >= 3 s sur HOME -> demande de homing. Memorisee tout de suite
  //       (avant le filtre "a l'arret") pour ne jamais la perdre ; le .ino la
  //       traitera des que les moteurs seront a l'arret.
  if (eHoming == EVT_TRES_LONG) { demandeHomingManuel = true; eHoming = EVT_AUCUN; }

  // 2. On n'agit qu'a l'arret : la file de segments est alors vide (pas de
  //    saturation, pas de desynchronisation de cibleX/cibleY).
  if (!mouvementTermine()) return false;

  // 3. Un seul evenement traite par tour (priorite : navigation, puis reglages)
  if      (eAbort  != EVT_AUCUN) { gererBoutonAbort(eAbort);       return true; }
  else if (eZmoins != EVT_AUCUN) { gererBoutonZMinus(eZmoins);     return true; }
  else if (eResume != EVT_AUCUN) { gererBoutonResume(eResume);     return true; }
  else if (eHoming != EVT_AUCUN) { gererBoutonHoming(eHoming);     return true; }
  else if (eCalib  != EVT_AUCUN) { gererBoutonCalibration(eCalib); return true; }
  return false;
}
