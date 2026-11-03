#pragma once
#include <Arduino.h>

// =====================================================================
//  CONFIGURATION MATERIELLE ET PARAMETRES MACHINE
//  (seul fichier a modifier pour adapter la machine)
// =====================================================================

// --- DRIVERS PAS-A-PAS (CNC Shield V3) ---
#define EN_PIN        8
#define X_STEP        2
#define X_DIR         5
#define Y_STEP        3
#define Y_DIR         6

#define ENDSTOP_X     9
#define ENDSTOP_Y     10

// --- BOUTONS CNC SHIELD V3 ---
#define BTN_ABORT     A0  // ABORT   : navigation colonne (court +Pas_X / long -Pas_X)
#define BTN_HOME      A1  // HOMING  : correction fine X (court +0.025 / long -0.025)
#define BTN_POINCON   A2  // RESUME  : changement de poincon (+/-20 mm en X)
#define BTN_SPINDIR   13  // CALIB   : correction fine Y (court +0.025 / long -0.025)
#define BTN_ZMOINS    11  // Z-      : changement de ligne (court +Pas_Y / long -Pas_Y) [pin limit Z du CNC shield]

// --- COMMUNICATION SERIE ESP32-CAM ---
#define RX_ESP        A3
#define TX_ESP        12
const unsigned long ESP_BAUD       = 9600;
const unsigned long TIMEOUT_ESP_MS = 12000;   // attente max d'une reponse de l'ESP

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
// Evite le decrochage (perte de pas) au demarrage, a l'arret et aux
// inversions de sens. Si la vitesse demandee est deja <= VITESSE_DEMARRAGE,
// aucune rampe n'est appliquee (mouvements de homing lents inchanges).
const float MOTEUR_VITESSE_DEMARRAGE = 800.0f;   // pas/s au demarrage/arret (pull-in) ~1 mm/s
const float MOTEUR_ACCELERATION      = 16000.0f; // pas/s^2 (~20 mm/s^2). Plus bas = plus doux

// --- PARCOURS GRILLE (grille.h) ---
// Rotation appliquee a la grille, en RADIANS, dans le sens HORAIRE (mettre une
// valeur negative pour tourner dans l'autre sens).
float GRILLE_ANGLE_RAD = 0.0020595f;
const float         GRILLE_PAS_CORRECTION_MM = 0.025f;  // pas des corrections fines X/Y
const unsigned long GRILLE_SEUIL_LONG_MS     = 1000;    // au-dela = appui long

// --- HOMING ---
const long  HOMING_MAX_PAS_RAPIDE    = 150000L;  // ~187 mm
const float HOMING_RECUL_MM          = 3.0;
const float HOMING_MAX_LENT_MM       = 10.0;
const float HOMING_MAX_DEGAGEMENT_MM = 10.0;     // l'original etait sans limite
const unsigned long HOMING_DEMI_PERIODE_RAPIDE_US     = 250;
const unsigned long HOMING_DEMI_PERIODE_RECUL_US      = 500;
const unsigned long HOMING_DEMI_PERIODE_LENT_US       = 1000;
const unsigned long HOMING_DEMI_PERIODE_DEGAGEMENT_US = 2000;
const unsigned long HOMING_PAUSE_MS = 100;
const float HOMING_X_POSITION_APRES_MM   = 5;  // deplacement apres le homing X
const unsigned long HOMING_X_PAUSE_APRES_MS = 200;
const float HOMING_Y_POSITION_CAPTEUR_MM = -10.0; // position attribuee au capteur Y

// --- PARAMETRES DE LA MATRICE ---
// Non "const" : modifiables a chaud depuis la page web de l'ESP (commande
// "SET:" traitee dans liaison_esp.h). Les valeurs ci-dessous sont les valeurs
// de depart appliquees au demarrage.
float X_START = 1.28;
float Y_START = -8.75;
float PAS_X   = 8.9565 ;
float PAS_Y   = 7.133;

const int NB_COLONNES = 15;
const int NB_LIGNES   = 12;
const int TOTAL_POINTS = NB_COLONNES * NB_LIGNES;

// --- CIBLES DE CALIBRATION (mm) ---
// Non "const" : modifiables a chaud depuis la page web de l'ESP (commande
// "SET:" traitee dans liaison_esp.h). Valeurs de depart ci-dessous.
float CIBLE1_X = 11.93,  CIBLE1_Y = -0.5;    // ligne verticale   -> DX
float CIBLE2_X = 5.8,   CIBLE2_Y = -5.758;   // ligne horizontale -> DY1
float CIBLE3_X = 141, CIBLE3_Y = -5.758;   // ligne horizontale -> DY2 (angle)
const unsigned long PAUSE_AVANT_MESURE_MS = 300;

// --- CORRECTIONS PAR DEFAUT (avant calibration) ---
const float CORRECTION_DX_DEFAUT = 0;
const float CORRECTION_DY_DEFAUT = 0;

// --- DIVERS ---
const unsigned long ANTI_REBOND_MS = 30;
const unsigned long DUREE_INIT_MS  = 1000;   // affichage "INITIALISATION"
