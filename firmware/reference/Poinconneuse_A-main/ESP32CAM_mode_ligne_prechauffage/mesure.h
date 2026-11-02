#pragma once
#include <Arduino.h>
#include <algorithm> // std::sort
#include <math.h>
#include "config.h"
#include "camera.h"
#include "detection.h"
#include "liaison_arduino.h"

// =====================================================================
//  SEQUENCE DE MESURE : machine a etats cadencee par millis()
//
//    IDLE -> ALLUMAGE -> PRECHAUFFAGE -> VERROUILLAGE -> CAPTURE -> FIN
//
//  demarrerMesure(mode)   lance une sequence (ne bloque pas)
//  serviceMesure()        a appeler a chaque tour de loop()
//  mesureEnCours()        true tant que la sequence n'est pas terminee
//
//  Seule attente restante : esp_camera_fb_get() (API du driver, ~1 trame).
// =====================================================================

enum ModeDetection { MODE_VERTICAL, MODE_HORIZONTAL };
enum EtatMesure    { M_IDLE, M_ALLUMAGE, M_PRECHAUFFAGE, M_VERROUILLAGE, M_CAPTURE, M_FIN };

EtatMesure    etatMesure  = M_IDLE;
ModeDetection modeCourant = MODE_VERTICAL;
unsigned long tEntreeEtat    = 0;   // millis() a l'entree dans l'etat courant
unsigned long tDerniereTrame = 0;   // millis() de la derniere purge / capture
unsigned long tempsStabilisation = 0;
unsigned long derniereMesureMs   = 0;   // pour choisir prechauffage chaud / froid

float deltas[NB_CAPTURES];
int   capturesValides = 0;
int   capturesTentees = 0;

bool mesureEnCours() {
  return etatMesure != M_IDLE;
}

void changerEtatMesure(EtatMesure e) {
  etatMesure  = e;
  tEntreeEtat = millis();
}

void demarrerMesure(ModeDetection mode) {
  modeCourant = mode;
  cameraSortirPowerDown();
  changerEtatMesure(M_ALLUMAGE);
}

// --- TRAITEMENT STATISTIQUE ET ENVOI (fin de sequence) ---
void envoyerResultat() {
  if (capturesValides < MIN_CAPTURES_VALIDES) {
    envoyerNoLine();
    return;
  }

  std::sort(deltas, deltas + capturesValides);

  // Moyenne tronquee : on ecarte les extremes
  int trim = (capturesValides >= 8) ? 2 : 1;
  float somme = 0.0;
  int compte = 0;
  for (int i = trim; i < (capturesValides - trim); i++) {
    somme += deltas[i];
    compte++;
  }
  float deltaMoyen = somme / compte;

  // Ecart-type des echantillons conserves = indice de confiance de la mesure
  float sommeCarres = 0.0f;
  for (int i = trim; i < (capturesValides - trim); i++) {
    sommeCarres += (deltas[i] - deltaMoyen) * (deltas[i] - deltaMoyen);
  }
  float ecartType = sqrtf(sommeCarres / compte);

  envoyerMesure(modeCourant == MODE_VERTICAL, deltaMoyen, ecartType, capturesValides);
}

void serviceMesure() {
  unsigned long maintenant = millis();

  switch (etatMesure) {
    case M_IDLE:
      break;

    // 1. Allumage : T_ALLUMAGE_MS apres PWDN bas, initialisation du driver
    case M_ALLUMAGE:
      if (maintenant - tEntreeEtat >= T_ALLUMAGE_MS) {
        if (!cameraInitialiser()) {
          envoyerNoLine();
          digitalWrite(PWDN_GPIO_NUM, HIGH);
          changerEtatMesure(M_IDLE);
          break;
        }
        cameraExpositionAuto(true);

        // 2. Duree de prechauffage selon l'anciennete de la derniere mesure
        tempsStabilisation = T_STAB_CHAUD_MS;
        if (derniereMesureMs == 0 || (maintenant - derniereMesureMs > T_FROID_APRES_MS)) {
          tempsStabilisation = T_STAB_FROID_MS;
        }

        tDerniereTrame = 0;
        changerEtatMesure(M_PRECHAUFFAGE);
      }
      break;

    // 3. Purge des trames pendant le prechauffage (une toutes les T_PURGE_MS)
    case M_PRECHAUFFAGE:
      if (maintenant - tEntreeEtat >= tempsStabilisation) {
        cameraExpositionAuto(false);   // verrouillage avant les mesures
        changerEtatMesure(M_VERROUILLAGE);
      } else if (maintenant - tDerniereTrame >= T_PURGE_MS) {
        cameraPurgerTrame();
        tDerniereTrame = millis();
      }
      break;

    // Pause apres le verrouillage
    case M_VERROUILLAGE:
      if (maintenant - tEntreeEtat >= T_VERROUILLAGE_MS) {
        capturesValides = 0;
        capturesTentees = 0;
        tDerniereTrame  = 0;
        changerEtatMesure(M_CAPTURE);
      }
      break;

    // 4. Captures (une toutes les T_ENTRE_CAPTURES_MS)
    case M_CAPTURE:
      if (capturesTentees >= NB_CAPTURES) {
        changerEtatMesure(M_FIN);
      } else if (maintenant - tDerniereTrame >= T_ENTRE_CAPTURES_MS) {
        camera_fb_t *fb = esp_camera_fb_get();
        if (fb) {
          float deltaVal = 0.0;
          bool ok = (modeCourant == MODE_VERTICAL) ? calculerDeltaX(fb, deltaVal) : calculerDeltaY(fb, deltaVal);
          if (ok) {
            deltas[capturesValides] = deltaVal;
            capturesValides++;
          }
          esp_camera_fb_return(fb);
        }
        capturesTentees++;
        tDerniereTrame = millis();
      }
      break;

    // 5. Extinction de la camera, 6. statistiques et envoi
    case M_FIN:
      cameraArreter();
      derniereMesureMs = millis();
      envoyerResultat();
      changerEtatMesure(M_IDLE);
      break;
  }
}
