#pragma once
#include <Arduino.h>
#include "config.h"

// =====================================================================
//  MOTEUR : generation des impulsions STEP cadencee par micros()
//
//  moteurLancer(...)   arme un mouvement (nb de pas, vitesse, arret capteur)
//  moteurService()     a appeler a chaque tour de loop()
//  moteurLibre()       true quand le mouvement est termine
// =====================================================================

// Condition d'arret anticipe (utilisee par le homing)
enum CondArret : uint8_t { ARRET_AUCUN, ARRET_ENDSTOP_LOW, ARRET_ENDSTOP_HIGH };

struct Moteur {
  bool actif;
  uint8_t stepPin;
  uint8_t endstopPin;
  CondArret condArret;
  long pasRestants;
  unsigned long demiPeriodeUs;
  unsigned long dernierFront;
  bool niveauStep;
  // --- Rampe trapezoidale ---
  float vitesse;        // vitesse courante (pas/s)
  float vitesseCible;   // vitesse de croisiere visee (pas/s)
  long  pasDecel;       // seuil sur pasRestants : debut de la deceleration
};

Moteur moteur = {false, X_STEP, 0, ARRET_AUCUN, 0, DEMI_PERIODE_PAS_US, 0, false, 0.0f, 0.0f, 0};

void moteurInit() {
  pinMode(EN_PIN, OUTPUT);
  pinMode(X_STEP, OUTPUT);
  pinMode(X_DIR, OUTPUT);
  pinMode(Y_STEP, OUTPUT);
  pinMode(Y_DIR, OUTPUT);
  pinMode(ENDSTOP_X, INPUT_PULLUP);
  pinMode(ENDSTOP_Y, INPUT_PULLUP);
  digitalWrite(EN_PIN, HIGH);   // drivers desactives au repos
}

void moteurActiver(bool actif) {
  digitalWrite(EN_PIN, actif ? LOW : HIGH);
}

void moteurLancer(uint8_t stepPin, uint8_t dirPin, int sens, long nbPas, unsigned long demiPeriodeUs, uint8_t endstopPin, CondArret cond) {
  digitalWrite(dirPin, sens);
  moteur.stepPin       = stepPin;
  moteur.endstopPin    = endstopPin;
  moteur.condArret     = cond;
  moteur.pasRestants   = nbPas;
  moteur.niveauStep    = false;

  // --- Profil de vitesse ---
  // La demi-periode demandee fixe la vitesse de croisiere : v = 1 / (2 * demiPeriode).
  float vCible = 500000.0f / (float)demiPeriodeUs;   // pas/s (1e6 / (2*demiPeriodeUs))
  moteur.vitesseCible = vCible;

  if (vCible <= MOTEUR_VITESSE_DEMARRAGE) {
    // Deja assez lent : aucune rampe (homing lent, degagement...).
    moteur.vitesse       = vCible;
    moteur.pasDecel      = 0;
    moteur.demiPeriodeUs = demiPeriodeUs;
  } else {
    // Demarrage a la vitesse de pull-in, montee jusqu'a vCible.
    moteur.vitesse = MOTEUR_VITESSE_DEMARRAGE;
    // Pas necessaires pour decelerer de vCible a VITESSE_DEMARRAGE : (v2^2 - v1^2) / (2a)
    float nd = (vCible * vCible - MOTEUR_VITESSE_DEMARRAGE * MOTEUR_VITESSE_DEMARRAGE)
               / (2.0f * MOTEUR_ACCELERATION);
    long ndPas = (long)nd;
    if (ndPas > nbPas / 2) ndPas = nbPas / 2;   // trajet court -> profil triangulaire
    moteur.pasDecel      = ndPas;
    moteur.demiPeriodeUs = (unsigned long)(500000.0f / moteur.vitesse);
  }

  digitalWrite(stepPin, LOW);
  moteur.dernierFront  = micros();
  moteur.actif         = (nbPas > 0);
}

bool moteurLibre() {
  return !moteur.actif;
}

// Recalcule la demi-periode du prochain pas selon la phase (accel / croisiere / decel).
// Appelee une fois par pas, sur le front montant.
void moteurMajVitesse() {
  // Intervalle du pas precedent (s) : une periode complete = 2 demi-periodes.
  float dt = 2.0f * (float)moteur.demiPeriodeUs * 1e-6f;

  if (moteur.pasRestants <= moteur.pasDecel) {
    // Deceleration
    moteur.vitesse -= MOTEUR_ACCELERATION * dt;
    if (moteur.vitesse < MOTEUR_VITESSE_DEMARRAGE) moteur.vitesse = MOTEUR_VITESSE_DEMARRAGE;
  } else if (moteur.vitesse < moteur.vitesseCible) {
    // Acceleration
    moteur.vitesse += MOTEUR_ACCELERATION * dt;
    if (moteur.vitesse > moteur.vitesseCible) moteur.vitesse = moteur.vitesseCible;
  }
  // sinon : croisiere (vitesse inchangee)

  moteur.demiPeriodeUs = (unsigned long)(500000.0f / moteur.vitesse);
}

void moteurService() {
  if (!moteur.actif) return;

  unsigned long maintenant = micros();
  if (maintenant - moteur.dernierFront < moteur.demiPeriodeUs) return;
  moteur.dernierFront = maintenant;

  if (!moteur.niveauStep) {
    // Avant chaque pas : condition d'arret (homing) puis compteur
    if (moteur.condArret == ARRET_ENDSTOP_LOW  && digitalRead(moteur.endstopPin) == LOW)  { moteur.actif = false; return; }
    if (moteur.condArret == ARRET_ENDSTOP_HIGH && digitalRead(moteur.endstopPin) == HIGH) { moteur.actif = false; return; }
    if (moteur.pasRestants <= 0) { moteur.actif = false; return; }

    moteurMajVitesse();   // ajuste demiPeriodeUs pour ce pas (rampe)

    digitalWrite(moteur.stepPin, HIGH);
    moteur.niveauStep = true;
  } else {
    digitalWrite(moteur.stepPin, LOW);
    moteur.niveauStep = false;
    moteur.pasRestants--;
  }
}
