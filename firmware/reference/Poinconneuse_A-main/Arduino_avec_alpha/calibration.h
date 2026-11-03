#pragma once
#include <Arduino.h>
#include <math.h>
#include "config.h"
#include "affichage.h"

// =====================================================================
//  CALIBRATION OPTIQUE : corrections DX / DY / angle alpha
//  et calcul de la position corrigee des trous de la matrice
// =====================================================================

float correctionDX  = CORRECTION_DX_DEFAUT;
float correctionDY  = CORRECTION_DY_DEFAUT;
float angleAlphaRad = 0.00;

// --- CALCUL DE POSITION : PARCOURS PAR LIGNES ENTIÈRES (GAUCHE A DROITE) ---
void calculerPositionMatrice(int index, float &outX, float &outY, int &outCol, int &outLig) {
  outLig = index / NB_COLONNES;
  outCol = index % NB_COLONNES;

  // 1. Coordonnées théoriques
  float nomX = X_START + (outCol * PAS_X);
  float nomY = Y_START + (outLig * PAS_Y);

  // 2. Pivot de rotation
  float dx = nomX - X_START;
  float dy = nomY - Y_START;

  float cosA = cos(angleAlphaRad);
  float sinA = sin(angleAlphaRad);

  // Application de la matrice de rotation + offsets d'alignement (DX, DY)
  outX = X_START + (dx * cosA - dy * sinA) + correctionDX;
  outY = Y_START + (dx * sinA + dy * cosA) + correctionDY;
}

// Enregistre les corrections mesurees sur les 3 cibles et les affiche
void enregistrerCalibration(float deltaX, float deltaY1, float deltaY2, bool okX, bool okY1, bool okY2) {
  float alpha = 0.0;
  if (okY1 && okY2) {
    float diffY = deltaY2 - deltaY1;
    float distPivots = CIBLE3_X - CIBLE2_X;
    alpha = atan2(diffY, distPivots) * (180.0f / 3.14159265f);
  }

  // Enregistrement des corrections globales
  correctionDX  = okX  ? deltaX  : 0.0f;
  correctionDY  = okY1 ? deltaY1 : 0.0f;
  angleAlphaRad = alpha * (3.14159265f / 180.0f);

  char bX[10], bY[10], bA[10];
  if (okX)  dtostrf(deltaX,  6, 2, bX); else strcpy(bX, " ERR  ");
  if (okY1) dtostrf(deltaY1, 6, 2, bY); else strcpy(bY, " ERR  ");
  dtostrf(alpha, 6, 2, bA);

  lcd.clear();
  lcd.setCursor(0, 0); lcd.print("[ MESURES ALIGNEMENT]");

  lcd.setCursor(0, 1);
  char l2[21]; snprintf(l2, sizeof(l2), "DX : %s mm        ", bX);
  lcd.print(l2);

  lcd.setCursor(0, 2);
  char l3[21]; snprintf(l3, sizeof(l3), "DY : %s mm        ", bY);
  lcd.print(l3);

  lcd.setCursor(0, 3);
  char l4[21]; snprintf(l4, sizeof(l4), "a  : %s deg        ", bA);
  lcd.print(l4);

  snprintf(line3Buf, sizeof(line3Buf), "DY : %s mm        ", bY);
  snprintf(line4Buf, sizeof(line4Buf), "a  : %s deg        ", bA);
}
