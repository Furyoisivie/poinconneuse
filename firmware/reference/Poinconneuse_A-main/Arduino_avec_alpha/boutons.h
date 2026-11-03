#pragma once
#include <Arduino.h>
#include "config.h"

// =====================================================================
//  BOUTONS : anti-rebond + detection de front descendant (INPUT_PULLUP)
//
//  boutonsService()          a chaque tour de loop() (lecture toutes les 5 ms)
//  boutonPresse(B_xxx)       true pendant un tour de loop() apres un appui valide
//  verrouillerBoutons(true)  procedure en cours : les appuis sont lus et ignores
//  verrouillerBoutons(false) retour au repos : rearme (un bouton maintenu ne
//                            redeclenche pas, il faut relacher puis rappuyer)
// =====================================================================

struct Bouton {
  uint8_t pin;
  bool etatStable;
  bool dernierLu;
  unsigned long tChangement;
};

enum { B_CIBLES = 0, B_POINCON, B_MATRICE, B_HOME, NB_BOUTONS };

Bouton boutons[NB_BOUTONS] = {
  {BTN_SPINDIR, HIGH, HIGH, 0},
  {BTN_POINCON, HIGH, HIGH, 0},
  {BTN_ABORT,   HIGH, HIGH, 0},
  {BTN_HOME,    HIGH, HIGH, 0}
};

const unsigned long PERIODE_LECTURE_BOUTONS_MS = 5;

bool          boutonsVerrouilles = false;      // true = procedure en cours
bool          appuis[NB_BOUTONS] = {false, false, false, false};
unsigned long tDerniereLectureBoutons = 0;

void boutonsInit() {
  for (uint8_t i = 0; i < NB_BOUTONS; i++) {
    pinMode(boutons[i].pin, INPUT_PULLUP);
  }
}

// Front descendant filtre : true une seule fois par appui
bool detecterAppui(Bouton &b) {
  bool lu = digitalRead(b.pin);
  if (lu != b.dernierLu) {
    b.dernierLu = lu;
    b.tChangement = millis();
  }
  if ((millis() - b.tChangement) >= ANTI_REBOND_MS && lu != b.etatStable) {
    b.etatStable = lu;
    return (lu == LOW);
  }
  return false;
}

// Prend l'etat courant comme reference
void rearmerBoutons() {
  for (uint8_t i = 0; i < NB_BOUTONS; i++) {
    bool lu = digitalRead(boutons[i].pin);
    boutons[i].etatStable  = lu;
    boutons[i].dernierLu   = lu;
    boutons[i].tChangement = millis();
    appuis[i] = false;
  }
}

// Verrouille (procedure en cours) ou deverrouille (retour au repos) les boutons
void verrouillerBoutons(bool verrou) {
  boutonsVerrouilles = verrou;
  if (!verrou) rearmerBoutons();
}

// A appeler a chaque tour de loop().
// Les appuis ne sont valables que pendant le tour ou ils sont detectes.
void boutonsService() {
  for (uint8_t i = 0; i < NB_BOUTONS; i++) appuis[i] = false;

  unsigned long maintenant = millis();
  if (maintenant - tDerniereLectureBoutons < PERIODE_LECTURE_BOUTONS_MS) return;
  tDerniereLectureBoutons = maintenant;

  for (uint8_t i = 0; i < NB_BOUTONS; i++) {
    bool appui = detecterAppui(boutons[i]);
    // Procedure en cours : l'appui est consomme et ignore (jamais mis en attente)
    appuis[i] = appui && !boutonsVerrouilles;
  }
}

bool boutonPresse(uint8_t index) {
  return appuis[index];
}
