#pragma once
#include <Arduino.h>

// =====================================================================
//  CONFIGURATION ESP32-CAM (AI-Thinker) ET PARAMETRES DE DETECTION
//  (seul fichier a modifier pour regler la camera / la ligne)
// =====================================================================

// --- PINS ESP32-CAM ---
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

#define FLASH_GPIO_NUM     4
#define RED_LED_GPIO_NUM  33

// --- LIAISON SERIE ARDUINO (UART2) ---
#define TX_PIN 14
#define RX_PIN 15
const unsigned long ARDUINO_BAUD = 9600;

// --- CAPTEUR (VGA 640x480, niveaux de gris) ---
const int CAMERA_WIDTH  = 640;
const int CAMERA_HEIGHT = 480;
const int XCLK_FREQ_HZ  = 20000000;

// --- ETALONNAGE OPTIQUE ---
const float TARGET_X     = 320.0f;    // centre image = axe du poincon
const float TARGET_Y     = 240.0f;
const float MM_PER_PIXEL = 0.0254f;

// --- ZONES D'INTERET ---
// Ligne verticale (mesure DX) : bande large en X, courte en Y
const int ROI_V_X_START = 160, ROI_V_X_END = 480;
const int ROI_V_Y_START = 190, ROI_V_Y_END = 290;
// Ligne horizontale (mesure DY) : bande courte en X, haute en Y
const int ROI_H_X_START = 270, ROI_H_X_END = 370;
const int ROI_H_Y_START = 80,  ROI_H_Y_END = 400;

// --- FILTRE ADAPTE (remplace les seuils fixes 30 et 0.4) ---
// SIGMA_LIGNE_PX = demi-largeur de la ligne en pixels
// (ex : ligne de 0,2 mm -> 0,2 / 0,0254 = 8 px -> sigma = 4)
const float SIGMA_LIGNE_PX = 4.0f;
const int   R_NOYAU        = 12;     // rayon du noyau = 3 * sigma
const float SNR_MIN        = 6.0f;   // pic / bruit : en dessous -> pas de ligne

// --- TIMINGS DE LA SEQUENCE DE MESURE (ms) ---
const unsigned long T_ALLUMAGE_MS       = 100;    // apres PWDN bas, avant init du driver
const unsigned long T_PURGE_MS          = 30;     // entre deux trames purgees (prechauffage)
const unsigned long T_VERROUILLAGE_MS   = 100;    // apres blocage AEC/AGC
const unsigned long T_ENTRE_CAPTURES_MS = 20;     // entre deux captures
const unsigned long T_STAB_CHAUD_MS     = 4000;   // prechauffage si mesure recente
const unsigned long T_STAB_FROID_MS     = 8000;   // prechauffage si demarrage a froid
const unsigned long T_FROID_APRES_MS    = 45000;  // au-dela -> considere a froid

// --- ECHANTILLONNAGE ---
const int NB_CAPTURES         = 10;
const int MIN_CAPTURES_VALIDES = 5;   // en dessous -> NO_LINE

// =====================================================================
//  OPTION WIFI : PANNEAU DE CONTROLE WEB  (camera + telecommande)
//
//  Decommentez ENABLE_WIFI pour compiler la version "panneau de controle" :
//  l'ESP diffuse l'image de la camera (snapshots) et sert une page web qui
//  permet de lancer le homing / la calibration et de changer les variables
//  de depart de la matrice (commandes transmises a l'Arduino par UART2). La
//  liaison Arduino reste active : pendant une calibration, l'ESP effectue les
//  mesures a la demande de l'Arduino, exactement comme en mode normal.
//  Laissez ENABLE_WIFI commente pour la version normale (sans WiFi).
// =====================================================================
#define ENABLE_WIFI

#ifdef ENABLE_WIFI
  // Mode point d'acces : l'ESP cree son propre reseau (robuste, sans infra).
  // Commentez WIFI_AP_MODE pour se connecter a un reseau existant (mode STA).
  // NB : ne pas nommer ce macro WIFI_MODE_AP -> conflit avec l'enum ESP-IDF.
  #define WIFI_AP_MODE

  const char WIFI_SSID[]     = "ESP32CAM-LIGNE";
  const char WIFI_PASSWORD[] = "12345678";   // >= 8 caracteres (WPA2)
  const int  WIFI_STREAM_PORT = 80;

  const uint8_t WIFI_JPEG_QUALITY = 80;       // qualite JPEG du flux (0-100)

  // Dessine les rectangles des ROI + la cible sur l'image (aide a l'alignement)
  #define WIFI_OVERLAY_ROI
#endif
