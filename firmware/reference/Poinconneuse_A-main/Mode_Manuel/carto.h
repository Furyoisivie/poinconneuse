#pragma once
#include <Arduino.h>
#include <string.h>
#include "config.h"
#include "calibration.h"   // correctionDX, correctionDY, angleAlphaRad

// =====================================================================
//  CARTOGRAPHIE DES VIS - VERSION MODE MANUEL (RAM UNIQUEMENT, PAS D'EEPROM)
//
//  Meme API que carto.h du projet principal (cartoNudge*, cartoOeil*_mm,
//  cartoIndex, cartoOrigine*), pour que grille.h fonctionne a l'identique,
//  MAIS les corrections vivent seulement en RAM et sont perdues a la mise
//  hors tension.
//
//  /!\ Choix volontaire : le mode manuel n'ECRIT PAS en EEPROM afin de ne
//      PAS ecraser la cartographie persistante du firmware principal
//      (memes adresses / meme "magic"). La persistance reste le role du
//      projet principal ; ici c'est un outil de positionnement manuel.
//
//  Dump USB (moniteur serie 115200) :
//    "GETMAP"   -> liste la table courante (en RAM)
//    "CLEARMAP" -> remet la table (RAM) a zero
// =====================================================================

// --- Donnees (RAM seulement) ---
float  cartoOrigineX = 0.0f, cartoOrigineY = 0.0f;
int8_t cartoTableX[TOTAL_POINTS];
int8_t cartoTableY[TOTAL_POINTS];

int8_t cartoClampPas(int v) {
  if (v >  127) return  127;
  if (v < -127) return -127;
  return (int8_t)v;
}

// Index (0..TOTAL_POINTS-1) d'un oeil (index = ligne * NB_COLONNES + colonne).
int cartoIndex(int col, int lig) { return lig * NB_COLONNES + col; }

// Correction manuelle propre a un oeil, convertie en mm.
float cartoOeilX_mm(int idx) { return cartoTableX[idx] * GRILLE_PAS_CORRECTION_MM; }
float cartoOeilY_mm(int idx) { return cartoTableY[idx] * GRILLE_PAS_CORRECTION_MM; }

// ---------------------------------------------------------------------
//  (RE)INITIALISATION
// ---------------------------------------------------------------------
void cartoRAZ() {
  cartoOrigineX = cartoOrigineY = 0.0f;
  for (int i = 0; i < TOTAL_POINTS; i++) { cartoTableX[i] = 0; cartoTableY[i] = 0; }
}

// A appeler dans setup() : carte vide a chaque demarrage (RAM, pas d'EEPROM).
void cartoInit() {
  cartoRAZ();
}

// ---------------------------------------------------------------------
//  MODIFICATIONS (appelees par les boutons de la grille)
// ---------------------------------------------------------------------
// Nudge de l'origine (fait sur le 1er oeil) : dx/dy en mm.
void cartoNudgeOrigine(float dx, float dy) {
  cartoOrigineX += dx;
  cartoOrigineY += dy;
}

// Nudge d'un oeil : sensPas = +1 ou -1 pas de GRILLE_PAS_CORRECTION_MM.
void cartoNudgeOeilX(int idx, int sensPas) {
  cartoTableX[idx] = cartoClampPas((int)cartoTableX[idx] + sensPas);
}
void cartoNudgeOeilY(int idx, int sensPas) {
  cartoTableY[idx] = cartoClampPas((int)cartoTableY[idx] + sensPas);
}

// ---------------------------------------------------------------------
//  DUMP SERIE (USB, 115200)
// ---------------------------------------------------------------------
void cartoImprimerSigne(float v) { if (v >= 0) Serial.print('+'); Serial.print(v, 3); }

void cartoDump() {
  Serial.println(F("=== CARTOGRAPHIE VIS (mm) - MODE MANUEL (RAM) ==="));
  Serial.print(F("ORG dX=")); cartoImprimerSigne(cartoOrigineX);
  Serial.print(F(" dY="));    cartoImprimerSigne(cartoOrigineY); Serial.println();

  // mX/mY = correction manuelle propre a l'oeil ; tX/tY = delta total
  // (origine + oeil), c.-a-d. l'ecart a la position theorique.
  for (int i = 0; i < TOTAL_POINTS; i++) {
    int lig = i / NB_COLONNES;
    int col = i % NB_COLONNES;
    float mX = cartoOeilX_mm(i);
    float mY = cartoOeilY_mm(i);
    float tX = cartoOrigineX + mX;
    float tY = cartoOrigineY + mY;
    Serial.print(F("MAP i=")); Serial.print(i);
    Serial.print(F(" C"));     Serial.print(col + 1);
    Serial.print(F(" L"));     Serial.print(lig + 1);
    Serial.print(F(" mX="));   cartoImprimerSigne(mX);
    Serial.print(F(" mY="));   cartoImprimerSigne(mY);
    Serial.print(F(" tX="));   cartoImprimerSigne(tX);
    Serial.print(F(" tY="));   cartoImprimerSigne(tY);
    Serial.println();
  }
  Serial.print(F("MAPEND n=")); Serial.println(TOTAL_POINTS);
}

// ---------------------------------------------------------------------
//  ECOUTE DES COMMANDES USB (GETMAP / CLEARMAP), non bloquante
// ---------------------------------------------------------------------
char    cartoCmdBuf[12];
uint8_t cartoCmdLen = 0;

void cartoTraiterCmd() {
  if      (strcmp(cartoCmdBuf, "GETMAP")   == 0) cartoDump();
  else if (strcmp(cartoCmdBuf, "CLEARMAP") == 0) {
    cartoRAZ();
    Serial.println(F("CARTO (RAM) EFFACEE"));
  }
}

// A appeler a chaque tour de loop().
void cartoServiceUSB() {
  while (Serial.available() > 0) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (cartoCmdLen > 0) { cartoCmdBuf[cartoCmdLen] = '\0'; cartoTraiterCmd(); cartoCmdLen = 0; }
    } else if (cartoCmdLen < sizeof(cartoCmdBuf) - 1) {
      cartoCmdBuf[cartoCmdLen++] = c;
    }
  }
}
