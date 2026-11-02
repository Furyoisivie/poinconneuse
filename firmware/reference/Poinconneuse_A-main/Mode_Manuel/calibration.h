#pragma once
#include <Arduino.h>

// =====================================================================
//  CALIBRATION ALLEGEE pour le MODE MANUEL
//
//  Le jog manuel (grille.h) et le dump carto (carto.h) ne lisent que ces
//  trois corrections globales. En mode manuel il n'y a ni ESP32-CAM ni
//  calibration 3 cibles : elles restent a 0 (aucun offset camera).
// =====================================================================

float correctionDX  = 0.0f;
float correctionDY  = 0.0f;
float angleAlphaRad = 0.0f;
