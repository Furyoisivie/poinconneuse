#pragma once
#include <Arduino.h>

// =====================================================================
//  CONFIG - VERSION "MODE MANUEL" (jog grille au clavier)
//
//  Reprise de Arduino_avec_alpha/config.h, allegee : on garde ce dont le
//  jog manuel a besoin (moteurs, boutons, LCD, homing, grille) et on retire
//  la partie ESP32-CAM / cibles de calibration, inutile ici.
//
//  /!\ Les valeurs mecaniques et de grille doivent rester identiques au
//      projet principal pour que le comportement soit le meme.
// =====================================================================

// --- DRIVERS PAS-A-PAS (CNC Shield V3) ---
#define EN_PIN        8
#define X_STEP        2
#define X_DIR         5
#define Y_STEP        3
#define Y_DIR         6

#define ENDSTOP_X     9
#define ENDSTOP_Y     10

// --- BOUTONS CNC SHIELD V3 (memes pins que le projet principal) ---
#define BTN_ABORT     A0  // ABORT   : colonne (court +Pas_X / long -Pas_X) ; 1er appui -> origine
#define BTN_HOME      A1  // HOMING  : correction fine X (court +0.02 / long -0.02)
#define BTN_POINCON   A2  // RESUME  : bascule poincon 2.5 <-> 2.0 mm (+/-20 mm en X)
#define BTN_SPINDIR   13  // CALIB   : correction fine Y (court +0.02 / long -0.02)
#define BTN_ZMOINS    11  // Z-      : ligne (court +Pas_Y / long -Pas_Y)

// --- LCD I2C 20x4 ---
#define LCD_ADRESSE   0x27
#define LCD_COLONNES  20
#define LCD_LIGNES    4

// --- MECANIQUE ---
const float PAS_PAR_MM = 800.0;
const unsigned long DEMI_PERIODE_PAS_US = 250;   // 250 us HIGH / 250 us LOW = 2 kHz
const float RATTRAPAGE_JEU_X_MM = 1.0f;          // depassement en X- avant retour en X+
const float DECALAGE_POINCON_MM = 20.0f;         // entraxe poincon 2.5 mm -> 2.0 mm

// --- RAMPE D'ACCELERATION (profil trapezoidal) ---
const float MOTEUR_VITESSE_DEMARRAGE = 800.0f;   // pas/s au demarrage/arret (pull-in) ~1 mm/s
const float MOTEUR_ACCELERATION      = 16000.0f; // pas/s^2 (~20 mm/s^2). Plus bas = plus doux

// --- PARCOURS GRILLE (grille.h) ---
// Rotation appliquee a la grille, en RADIANS, sens HORAIRE (negatif = autre sens).
float GRILLE_ANGLE_RAD = 0.0020595f;
const float         GRILLE_PAS_CORRECTION_MM = 0.02f;   // <-- pas des corrections fines X/Y (mm)
const unsigned long GRILLE_SEUIL_LONG_MS      = 1000;   // au-dela = appui long
const unsigned long GRILLE_SEUIL_TRES_LONG_MS = 3000;   // maintien >= 3 s sur HOME = homing

// --- HOMING (reference au demarrage) ---
const long  HOMING_MAX_PAS_RAPIDE    = 150000L;  // ~187 mm
const float HOMING_RECUL_MM          = 3.0;
const float HOMING_MAX_LENT_MM       = 10.0;
const float HOMING_MAX_DEGAGEMENT_MM = 10.0;
const unsigned long HOMING_DEMI_PERIODE_RAPIDE_US     = 250;
const unsigned long HOMING_DEMI_PERIODE_RECUL_US      = 500;
const unsigned long HOMING_DEMI_PERIODE_LENT_US       = 1000;
const unsigned long HOMING_DEMI_PERIODE_DEGAGEMENT_US = 2000;
const unsigned long HOMING_PAUSE_MS = 100;
const float HOMING_X_POSITION_APRES_MM   = 5;    // deplacement apres le homing X
const unsigned long HOMING_X_PAUSE_APRES_MS = 200;
const float HOMING_Y_POSITION_CAPTEUR_MM = -10.0; // position attribuee au capteur Y

// --- PARAMETRES DE LA MATRICE ---
float X_START = 1.28;
float Y_START = -8.75;
float PAS_X   = 8.9565;
float PAS_Y   = 7.133;

const int NB_COLONNES = 15;
const int NB_LIGNES   = 12;
const int TOTAL_POINTS = NB_COLONNES * NB_LIGNES;

// --- DIVERS ---
const unsigned long ANTI_REBOND_MS = 30;
const unsigned long DUREE_INIT_MS  = 1000;   // affichage "INITIALISATION"
