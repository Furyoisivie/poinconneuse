// =====================================================================
//  POINCONNEUSE PAPIER PHOTO - DETECTION DE LIGNE ESP32-CAM
//  (version non bloquante, filtre adapte)
//
//  Organisation des fichiers (onglets) :
//    config.h            pins, ROI, etalonnage, filtre, timings, option WiFi
//    liaison_arduino.h   UART2 : commandes recues, reponses envoyees
//    camera.h            OV2640 : config, allumage / extinction
//    detection.h         projection ROI + convolution + sub-pixel
//    mesure.h            machine a etats de la sequence de mesure
//    wifi_camera.h       option ENABLE_WIFI : retour camera MJPEG (page web)
//
//  Les .h sont "header-only" et inclus une seule fois ici, dans l'ordre
//  des dependances : une seule unite de compilation, pas d'extern.
// =====================================================================

#include "esp_camera.h"

#include "config.h"
#include "liaison_arduino.h"
#include "camera.h"
#include "detection.h"
#include "mesure.h"
#ifdef ENABLE_WIFI
  #include "wifi_camera.h"
#endif

void setup() {
  cameraInitPins();
  construireNoyau();
#ifdef ENABLE_WIFI
  // Mode retour camera : WiFi + camera allumee + serveur web (pas de mesure)
  wifiCameraInit();
#else
  liaisonArduinoInit();
#endif
}

void loop() {
#ifdef ENABLE_WIFI
  // Diffusion MJPEG du flux camera vers la page web
  wifiCameraService();
#else
  char cmd[32];
  if (lireCommande(cmd, sizeof(cmd))) {
    // Une commande recue pendant une mesure est ignoree (l'Arduino attend
    // toujours la reponse avant d'en envoyer une autre)
    if (!mesureEnCours()) {
      if (strcmp(cmd, "MODE_X") == 0 || strcmp(cmd, "MEASURE_X") == 0) {
        demarrerMesure(MODE_VERTICAL);
      }
      else if (strcmp(cmd, "MODE_Y") == 0 || strcmp(cmd, "MEASURE_Y") == 0) {
        demarrerMesure(MODE_HORIZONTAL);
      }
    }
  }

  serviceMesure();
#endif
}
