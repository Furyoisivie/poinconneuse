#pragma once
#include <Arduino.h>
#include "config.h"
#include "moteur.h"

// =====================================================================
//  MOUVEMENTS EN MM : file de segments executes a la suite
//
//  deplacerVersX(mm) / deplacerVersY(mm)   enfilent 1 a 2 segments
//  mouvementService()                      a chaque tour de loop()
//  mouvementTermine()                      true quand la file est vide
//
//  posX/posY   = position reelle (mise a jour a la fin de chaque segment)
//  cibleX/Y    = position commandee (fin de la file)
// =====================================================================

float posX = 0.0;
float posY = 0.0;
float cibleX = 0.0;
float cibleY = 0.0;

enum Axe : uint8_t { AXE_X, AXE_Y };

struct Segment {
  Axe axe;
  int sens;
  long pas;
  float posFin;
};

const uint8_t FILE_TAILLE = 4;
Segment fileMouv[FILE_TAILLE];
uint8_t fileTete  = 0;
uint8_t fileQueue = 0;
bool    segmentEnCours = false;
Segment segmentCourant;

void ajouterSegment(Axe axe, int sens, float distanceMm, float posFin) {
  uint8_t suivant = (fileQueue + 1) % FILE_TAILLE;
  if (suivant == fileTete) return;   // File pleine (3 segments max par deplacement)

  fileMouv[fileQueue].axe    = axe;
  fileMouv[fileQueue].sens   = sens;
  fileMouv[fileQueue].pas    = distanceMm * PAS_PAR_MM;   // meme conversion que l'original
  fileMouv[fileQueue].posFin = posFin;
  fileQueue = suivant;
}

void mouvementService() {
  if (!moteurLibre()) return;

  // Le segment courant vient de se terminer : mise a jour de la position reelle
  if (segmentEnCours) {
    if (segmentCourant.axe == AXE_X) posX = segmentCourant.posFin;
    else                             posY = segmentCourant.posFin;
    segmentEnCours = false;
  }

  if (fileTete == fileQueue) return;   // Rien en attente

  segmentCourant = fileMouv[fileTete];
  fileTete = (fileTete + 1) % FILE_TAILLE;

  if (segmentCourant.axe == AXE_X) {
    moteurLancer(X_STEP, X_DIR, segmentCourant.sens, segmentCourant.pas, DEMI_PERIODE_PAS_US, 0, ARRET_AUCUN);
  } else {
    moteurLancer(Y_STEP, Y_DIR, segmentCourant.sens, segmentCourant.pas, DEMI_PERIODE_PAS_US, 0, ARRET_AUCUN);
  }
  segmentEnCours = true;
}

bool mouvementTermine() {
  return moteurLibre() && !segmentEnCours && (fileTete == fileQueue);
}

// Vide la file et arrete le moteur (a utiliser pour un futur bouton STOP)
void mouvementAnnuler() {
  fileTete = fileQueue;
  segmentEnCours = false;
  moteur.actif = false;
  cibleX = posX;
  cibleY = posY;
}

void deplacerVersX(float targetX) {
  float delta = targetX - cibleX;
  if (fabs(delta) <= 0.001f) return;

  if (delta > 0) {
    ajouterSegment(AXE_X, HIGH, delta, targetX);
  } else {
    // Rattrapage de jeu (Backlash) lors des mouvements vers X-
    float intermediateX = targetX - RATTRAPAGE_JEU_X_MM;
    ajouterSegment(AXE_X, LOW,  cibleX - intermediateX, intermediateX);
    ajouterSegment(AXE_X, HIGH, targetX - intermediateX, targetX);
  }
  cibleX = targetX;
}

void deplacerVersY(float targetY) {
  float deltaY = targetY - cibleY;
  if (fabs(deltaY) > 0.001f) {
    int sens = (deltaY > 0) ? HIGH : LOW;
    ajouterSegment(AXE_Y, sens, fabs(deltaY), targetY);
    cibleY = targetY;
  }
}

// Fixe la position connue apres un homing (reel + commande)
void fixerPositionX(float x) { posX = x; cibleX = x; }
void fixerPositionY(float y) { posY = y; cibleY = y; }
