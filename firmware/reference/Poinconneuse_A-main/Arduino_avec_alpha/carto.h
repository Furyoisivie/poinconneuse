#pragma once
#include <Arduino.h>
#include <EEPROM.h>
#include <string.h>
#include "config.h"
#include "calibration.h"   // correctionDX, correctionDY, angleAlphaRad

// =====================================================================
//  CARTOGRAPHIE DES VIS (corrections manuelles par oeil, persistante)
//
//  Trois deltas s'ajoutent a la position theorique d'un oeil de la grille :
//    1. correctionDX/DY  : delta CAMERA, mesure par la calibration 3 cibles
//                          (calibration.h). Commun a toute la grille.
//    2. cartoOrigine      : nudge manuel realise sur le 1er oeil (col 0, lig 0).
//                          Decale TOUTE la grille -> origine plus proche du reel.
//    3. cartoTable[oeil]  : nudge manuel PROPRE a chaque oeil, en pas de
//                          GRILLE_PAS_CORRECTION_MM, stocke sur 1 octet / axe.
//
//  Position reelle d'un oeil = theorique + (1) + (2) + (3).
//
//  Persistance : origine + table sont sauvegardees en EEPROM et rechargees
//  au demarrage -> la carte se construit "au fur et a mesure", meme entre
//  deux mises sous tension. (Le delta camera, lui, est refait a chaque
//  calibration ; il n'est pas persiste.)
//
//  Dump USB (moniteur serie 115200) :
//    "GETMAP"   -> liste la table (une ligne "MAP ..." par oeil)
//    "CLEARMAP" -> remet toute la carte a zero
// =====================================================================

// --- Donnees persistantes (image RAM) ---
float  cartoOrigineX = 0.0f, cartoOrigineY = 0.0f;
int8_t cartoTableX[TOTAL_POINTS];
int8_t cartoTableY[TOTAL_POINTS];

// --- EEPROM : plan memoire ---
//   [0..1]  magic (version)      [2..5] origineX   [6..9] origineY
//   [10..]  table : 2 octets par oeil (X puis Y) -> TOTAL_POINTS*2 octets
//   Fin = 10 + TOTAL_POINTS*2 (=370 o pour 180 oeils) -> tient dans 1 Ko.
const uint16_t CARTO_EE_MAGIC      = 0xC0DE;   // change si le format evolue
const int      CARTO_EE_MAGIC_ADDR = 0;
const int      CARTO_EE_ORIG_ADDR  = 2;
const int      CARTO_EE_TABLE_ADDR = 10;

int8_t cartoClampPas(int v) {
  if (v >  127) return  127;
  if (v < -127) return -127;
  return (int8_t)v;
}

// Index (0..TOTAL_POINTS-1) d'un oeil : meme convention que la matrice
// (index = ligne * NB_COLONNES + colonne).
int cartoIndex(int col, int lig) { return lig * NB_COLONNES + col; }

// Correction manuelle propre a un oeil, convertie en mm.
float cartoOeilX_mm(int idx) { return cartoTableX[idx] * GRILLE_PAS_CORRECTION_MM; }
float cartoOeilY_mm(int idx) { return cartoTableY[idx] * GRILLE_PAS_CORRECTION_MM; }

// ---------------------------------------------------------------------
//  EEPROM
// ---------------------------------------------------------------------
void cartoRAZ() {
  cartoOrigineX = cartoOrigineY = 0.0f;
  for (int i = 0; i < TOTAL_POINTS; i++) { cartoTableX[i] = 0; cartoTableY[i] = 0; }
}

void cartoSauverOrigine() {
  EEPROM.put(CARTO_EE_ORIG_ADDR,     cartoOrigineX);   // put = update (n'ecrit
  EEPROM.put(CARTO_EE_ORIG_ADDR + 4, cartoOrigineY);   //  que les octets qui changent)
}

void cartoSauverOeil(int idx) {
  EEPROM.update(CARTO_EE_TABLE_ADDR + idx * 2,     (uint8_t)cartoTableX[idx]);
  EEPROM.update(CARTO_EE_TABLE_ADDR + idx * 2 + 1, (uint8_t)cartoTableY[idx]);
}

void cartoSauverTout() {
  uint16_t magic = CARTO_EE_MAGIC;
  EEPROM.put(CARTO_EE_MAGIC_ADDR, magic);
  cartoSauverOrigine();
  for (int i = 0; i < TOTAL_POINTS; i++) cartoSauverOeil(i);
}

// A appeler dans setup() : recharge la carte, ou l'initialise si l'EEPROM
// est vierge (premier flash) / d'un ancien format.
void cartoInit() {
  uint16_t magic;
  EEPROM.get(CARTO_EE_MAGIC_ADDR, magic);
  if (magic != CARTO_EE_MAGIC) {   // EEPROM vierge : on part d'une carte a zero
    cartoRAZ();
    cartoSauverTout();
    return;
  }
  EEPROM.get(CARTO_EE_ORIG_ADDR,     cartoOrigineX);
  EEPROM.get(CARTO_EE_ORIG_ADDR + 4, cartoOrigineY);
  for (int i = 0; i < TOTAL_POINTS; i++) {
    cartoTableX[i] = (int8_t)EEPROM.read(CARTO_EE_TABLE_ADDR + i * 2);
    cartoTableY[i] = (int8_t)EEPROM.read(CARTO_EE_TABLE_ADDR + i * 2 + 1);
  }
}

// ---------------------------------------------------------------------
//  MODIFICATIONS (appelees par les boutons de la grille)
// ---------------------------------------------------------------------
// Nudge de l'origine (fait sur le 1er oeil) : dx/dy en mm. Persiste aussitot.
void cartoNudgeOrigine(float dx, float dy) {
  cartoOrigineX += dx;
  cartoOrigineY += dy;
  cartoSauverOrigine();
}

// Nudge d'un oeil : sensPas = +1 ou -1 pas de GRILLE_PAS_CORRECTION_MM.
void cartoNudgeOeilX(int idx, int sensPas) {
  cartoTableX[idx] = cartoClampPas((int)cartoTableX[idx] + sensPas);
  cartoSauverOeil(idx);
}
void cartoNudgeOeilY(int idx, int sensPas) {
  cartoTableY[idx] = cartoClampPas((int)cartoTableY[idx] + sensPas);
  cartoSauverOeil(idx);
}

// ---------------------------------------------------------------------
//  DUMP SERIE (USB, 115200)
// ---------------------------------------------------------------------
void cartoImprimerSigne(float v) { if (v >= 0) Serial.print('+'); Serial.print(v, 3); }

void cartoDump() {
  Serial.println(F("=== CARTOGRAPHIE VIS (mm) ==="));
  Serial.print(F("CAM dX=")); cartoImprimerSigne(correctionDX);
  Serial.print(F(" dY="));    cartoImprimerSigne(correctionDY);
  Serial.print(F(" alpha=")); Serial.print(angleAlphaRad, 5); Serial.println(F(" rad"));
  Serial.print(F("ORG dX=")); cartoImprimerSigne(cartoOrigineX);
  Serial.print(F(" dY="));    cartoImprimerSigne(cartoOrigineY); Serial.println();

  // mX/mY = correction manuelle propre a l'oeil ; tX/tY = delta total
  // (camera + origine + oeil), c.-a-d. l'ecart reel a la position theorique.
  for (int i = 0; i < TOTAL_POINTS; i++) {
    int lig = i / NB_COLONNES;
    int col = i % NB_COLONNES;
    float mX = cartoOeilX_mm(i);
    float mY = cartoOeilY_mm(i);
    float tX = correctionDX + cartoOrigineX + mX;
    float tY = correctionDY + cartoOrigineY + mY;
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
    cartoSauverTout();
    Serial.println(F("CARTO EFFACEE"));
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
