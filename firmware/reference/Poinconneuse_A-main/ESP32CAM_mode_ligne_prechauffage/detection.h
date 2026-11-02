#pragma once
#include <Arduino.h>
#include <math.h>
#include "esp_camera.h"
#include "config.h"

// =====================================================================
//  DETECTION DE LIGNE : projection 1D de la ROI + filtre adapte
//
//  construireNoyau()          une fois, dans setup()
//  calculerDeltaX(fb, mm)     ligne verticale   -> ecart en mm / TARGET_X
//  calculerDeltaY(fb, mm)     ligne horizontale -> ecart en mm / TARGET_Y
// =====================================================================

static float noyau[2 * R_NOYAU + 1];
static float reponse[CAMERA_WIDTH];  // CAMERA_WIDTH >= CAMERA_HEIGHT : sert aux deux axes

// --- NOYAU "CHAPEAU MEXICAIN" A MOYENNE NULLE ---
// Moyenne nulle -> le niveau de fond et un gradient lineaire d'eclairage
// sont annules par la convolution, et le bruit pixel est lisse.
void construireNoyau() {
  float somme = 0.0f;
  for (int k = -R_NOYAU; k <= R_NOYAU; k++) {
    float u = (float)(k * k) / (SIGMA_LIGNE_PX * SIGMA_LIGNE_PX);
    noyau[k + R_NOYAU] = (1.0f - u) * expf(-0.5f * u);
    somme += noyau[k + R_NOYAU];
  }
  for (int k = 0; k <= 2 * R_NOYAU; k++) {
    noyau[k] -= somme / (2 * R_NOYAU + 1);
  }
}

// --- LOCALISATION SUB-PIXEL D'UNE LIGNE SOMBRE DANS profil[x0..x1[ ---
// Retourne false si le pic n'est pas assez net par rapport au bruit.
bool localiserLigne(const float* profil, int x0, int x1, float &position, float &snr) {
  int debut = x0 + R_NOYAU;
  int fin   = x1 - R_NOYAU;

  // 1. Convolution 1D : ligne sombre -> pic positif dans "reponse"
  int   iPic = debut;
  float vPic = -1e30f;
  for (int x = debut; x < fin; x++) {
    float acc = 0.0f;
    for (int k = -R_NOYAU; k <= R_NOYAU; k++) {
      acc += noyau[k + R_NOYAU] * profil[x + k];
    }
    reponse[x] = -acc;
    if (reponse[x] > vPic) { vPic = reponse[x]; iPic = x; }
  }

  // 2. Bruit = ecart-type de la reponse hors de la zone du pic
  //    -> critere de validite relatif au bruit reel, pas une constante
  float s1 = 0.0f, s2 = 0.0f;
  int   n  = 0;
  for (int x = debut; x < fin; x++) {
    if (abs(x - iPic) <= 2 * R_NOYAU) continue;
    s1 += reponse[x];
    s2 += reponse[x] * reponse[x];
    n++;
  }
  if (n < 20) return false;
  float moy   = s1 / n;
  float bruit = sqrtf(max(s2 / n - moy * moy, 1e-6f));
  snr = (vPic - moy) / bruit;
  if (snr < SNR_MIN) return false;

  // 3. Interpolation parabolique sur les 3 points autour du pic
  if (iPic <= debut || iPic >= fin - 1) return false;   // pic colle au bord de la ROI
  float a = reponse[iPic - 1];
  float b = reponse[iPic];
  float c = reponse[iPic + 1];
  float denom = a - 2.0f * b + c;
  float d = (denom < 0.0f) ? 0.5f * (a - c) / denom : 0.0f;
  position = iPic + d;
  return true;
}

// --- LIGNE VERTICALE (DX) : projection colonnes puis filtre adapte ---
bool calculerDeltaX(camera_fb_t *fb, float &deltaMmOut) {
  int width = fb->width;
  static float profil[CAMERA_WIDTH];

  for (int x = ROI_V_X_START; x < ROI_V_X_END; x++) {
    uint32_t sommeColonne = 0;
    for (int y = ROI_V_Y_START; y < ROI_V_Y_END; y++) {
      sommeColonne += fb->buf[y * width + x];
    }
    profil[x] = (float)sommeColonne / (ROI_V_Y_END - ROI_V_Y_START);
  }

  float posX_ligne, snr;
  if (!localiserLigne(profil, ROI_V_X_START, ROI_V_X_END, posX_ligne, snr)) return false;

  float deltaPx = posX_ligne - TARGET_X;
  deltaMmOut = deltaPx * MM_PER_PIXEL;
  return true;
}

// --- LIGNE HORIZONTALE (DY) : projection lignes puis filtre adapte ---
bool calculerDeltaY(camera_fb_t *fb, float &deltaMmOut) {
  int width = fb->width;
  static float profil[CAMERA_HEIGHT];

  for (int y = ROI_H_Y_START; y < ROI_H_Y_END; y++) {
    uint32_t sommeLigne = 0;
    for (int x = ROI_H_X_START; x < ROI_H_X_END; x++) {
      sommeLigne += fb->buf[y * width + x];
    }
    profil[y] = (float)sommeLigne / (ROI_H_X_END - ROI_H_X_START);
  }

  float posY_ligne, snr;
  if (!localiserLigne(profil, ROI_H_Y_START, ROI_H_Y_END, posY_ligne, snr)) return false;

  float deltaPx = posY_ligne - TARGET_Y;
  deltaMmOut = deltaPx * MM_PER_PIXEL;
  return true;
}
