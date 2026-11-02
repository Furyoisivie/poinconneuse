#pragma once
#include <Arduino.h>

// =====================================================================
//  TEMPORISATION NON BLOQUANTE (millis)
//
//  Tempo t;
//  tempoLancer(t, 300);           // arme 300 ms
//  if (tempoEcoulee(t)) { ... }   // vrai une seule fois, a l'echeance
// =====================================================================

struct Tempo {
  unsigned long debut;
  unsigned long duree;
  bool actif;
};

void tempoLancer(Tempo &t, unsigned long ms) {
  t.debut = millis();
  t.duree = ms;
  t.actif = true;
}

// Retourne true une seule fois, quand la duree est ecoulee
bool tempoEcoulee(Tempo &t) {
  if (!t.actif) return false;
  if (millis() - t.debut >= t.duree) {
    t.actif = false;
    return true;
  }
  return false;
}

void tempoAnnuler(Tempo &t) {
  t.actif = false;
}
