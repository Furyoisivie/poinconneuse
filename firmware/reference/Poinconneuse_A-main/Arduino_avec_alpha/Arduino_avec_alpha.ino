// =====================================================================
//  POINCONNEUSE PAPIER PHOTO - CONTROLEUR ARDUINO (version non bloquante)
//
//  Organisation des fichiers (onglets) :
//    config.h        pins, constantes mecaniques, matrice, timings
//    tempo.h         temporisation millis()
//    boutons.h       anti-rebond et detection d'appui
//    moteur.h        generation des pas (micros)
//    mouvements.h    file de segments, deplacerVersX/Y, posX/posY
//    homing.h        homing d'un axe en phases
//    affichage.h     LCD 20x4
//    liaison_esp.h   reception ESP32-CAM, mesures DX/DY
//    calibration.h   corrections DX/DY/alpha, position des trous
//    sequences.h     machine a etats principale
//
//  Les .h sont "header-only" et inclus une seule fois ici, dans l'ordre
//  des dependances : une seule unite de compilation, pas d'extern.
// =====================================================================

#include <LiquidCrystal_I2C.h>
#include <SoftwareSerial.h>

#include "config.h"
#include "tempo.h"
#include "boutons.h"
#include "moteur.h"
#include "mouvements.h"
#include "homing.h"
#include "affichage.h"
#include "liaison_esp.h"
#include "calibration.h"
#include "carto.h"
#include "grille.h"
#include "sequences.h"

void setup() {
  moteurInit();
  boutonsInit();

  Serial.begin(115200);
  liaisonEspInit();
  affichageInit();
  cartoInit();          // recharge la cartographie des vis depuis l'EEPROM

  logEvent("Demarrage...");
  updateLCD("INITIALISATION");
  tempoLancer(tempo, DUREE_INIT_MS);   // "PRET" s'affiche apres 1 s (etat ETAT_INIT)
  verrouillerBoutons(true);            // boutons bloques tant que l'init n'est pas finie
}


void loop() {
  // Services non bloquants, a chaque tour
  moteurService();      // fronts STEP
  mouvementService();   // enchainement des segments de la file
  ecouterESP32();       // reception ESP32 caractere par caractere
  cartoServiceUSB();    // commandes USB GETMAP / CLEARMAP (dump cartographie)
  boutonsService();     // lecture des boutons (ignores si procedure en cours)
 
  // Machine a etats
  sequencesService();

}
