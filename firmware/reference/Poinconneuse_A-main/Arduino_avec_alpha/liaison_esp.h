#pragma once
#include <Arduino.h>
#include <SoftwareSerial.h>
#include <string.h>
#include <stdlib.h>
#include "config.h"
#include "tempo.h"
#include "moteur.h"       // moteurLibre()
#include "mouvements.h"   // posX, posY
#include "affichage.h"

// =====================================================================
//  LIAISON ESP32-CAM (jamais bloquante)
//
//  ecouterESP32()                   a chaque tour de loop()
//  lancerMesureESP("MODE_X","DX:")  envoie la commande, arme le timeout
//  mesureESPDisponible()            true quand "mesure" contient le resultat
//
//  Protocole recu de l'ESP :
//    - reponses de mesure : "DX:1.234[;S:0.006;N:9]" / "DY:..." / "NO_LINE"
//    - commandes de la page web (l'ESP agit comme telecommande) :
//        "HOME"        -> demande de homing
//        "CALIB"       -> demande de calibration (procedure 3 cibles)
//        "SET:XS=..;YS=..;PX=..;PY=..;C1X=..;..;C3Y=.." -> variables de depart
//                         de la matrice + cibles de calibration
//        "GETPARAMS"   -> l'Arduino repond "PARAMS:XS=..;..;C3Y=.."
//        "GETPOS"      -> l'Arduino repond "POS:X=..;Y=.." (position courante,
//                         seulement au repos pour ne pas perturber les pas)
// =====================================================================

SoftwareSerial espSerial(RX_ESP, TX_ESP);

struct MesureESP {
  bool enAttente;
  bool terminee;
  bool ok;
  float valeur;
  char entete[4];
  Tempo timeout;
};

MesureESP mesure = {false, false, false, 0.0f, "", {0, 0, false}};

char    espBuf[160];
uint8_t espLen = 0;

// Demandes emises par la page web, consommees par la machine a etats (au repos
// seulement, voir sequences.h). Meme role que boutonPresse() pour les boutons.
bool espHomingDemande = false;
bool espCalibDemande  = false;

void liaisonEspInit() {
  espSerial.begin(ESP_BAUD);
}

// Accumule les octets recus ; retourne true quand une ligne complete est prete
bool lireLigneESP(char* ligne, uint8_t taille) {
  while (espSerial.available() > 0) {
    char c = espSerial.read();
    if (c == '\n') {
      espBuf[espLen] = '\0';
      strncpy(ligne, espBuf, taille - 1);
      ligne[taille - 1] = '\0';
      espLen = 0;
      return true;
    }
    if (c == '\r') continue;
    if (espLen < sizeof(espBuf) - 1) espBuf[espLen++] = c;
  }
  return false;
}

void viderESP() {
  while (espSerial.available() > 0) espSerial.read();
  espLen = 0;
}

// Envoie la commande et arme le timeout (ex-acquerirValeurESP)
void lancerMesureESP(const char* commande, const char* entete) {
  viderESP();
  espSerial.println(commande);

  strncpy(mesure.entete, entete, 3);
  mesure.entete[3] = '\0';
  mesure.enAttente = true;
  mesure.terminee  = false;
  mesure.ok        = false;
  mesure.valeur    = 0.0f;
  tempoLancer(mesure.timeout, TIMEOUT_ESP_MS);
}

// true quand un resultat (ou le timeout) est disponible dans "mesure"
bool mesureESPDisponible() {
  if (mesure.terminee) return true;
  if (tempoEcoulee(mesure.timeout)) {
    mesure.enAttente = false;
    mesure.terminee  = true;
    mesure.ok        = false;
    mesure.valeur    = 0.0f;
    return true;
  }
  return false;
}

// Renvoie a l'ESP les variables de depart + cibles courantes (rep. "GETPARAMS")
void envoyerParamsESP() {
  espSerial.print("PARAMS:XS="); espSerial.print(X_START, 4);
  espSerial.print(";YS=");       espSerial.print(Y_START, 4);
  espSerial.print(";PX=");       espSerial.print(PAS_X, 4);
  espSerial.print(";PY=");       espSerial.print(PAS_Y, 4);
  espSerial.print(";C1X=");      espSerial.print(CIBLE1_X, 4);
  espSerial.print(";C1Y=");      espSerial.print(CIBLE1_Y, 4);
  espSerial.print(";C2X=");      espSerial.print(CIBLE2_X, 4);
  espSerial.print(";C2Y=");      espSerial.print(CIBLE2_Y, 4);
  espSerial.print(";C3X=");      espSerial.print(CIBLE3_X, 4);
  espSerial.print(";C3Y=");      espSerial.println(CIBLE3_Y, 4);
}

// Renvoie a l'ESP la position courante (reponse a "GETPOS")
void envoyerPositionESP() {
  espSerial.print("POS:X="); espSerial.print(posX, 2);
  espSerial.print(";Y=");    espSerial.println(posY, 2);
}

// Lit un champ "cle=valeur" dans une trame ("XS=1.28;..." -> 1.28)
float lireChampEsp(const char* trame, const char* cle) {
  const char* p = strstr(trame, cle);
  return p ? atof(p + strlen(cle)) : 0.0f;
}

// Traite une commande venant de la page web. true si "msg" en etait une.
bool traiterCommandeWeb(const char* msg) {
  if (strcmp(msg, "HOME") == 0)      { espHomingDemande = true; return true; }
  if (strcmp(msg, "CALIB") == 0)     { espCalibDemande  = true; return true; }
  if (strcmp(msg, "GETPARAMS") == 0) { envoyerParamsESP();      return true; }
  if (strcmp(msg, "GETPOS") == 0) {
    // Emission seulement au repos : la transmission SoftwareSerial (bloquante)
    // figerait la generation des pas pendant un mouvement.
    if (moteurLibre()) envoyerPositionESP();
    return true;
  }
  if (strncmp(msg, "SET:", 4) == 0) {
    X_START  = lireChampEsp(msg, "XS=");
    Y_START  = lireChampEsp(msg, "YS=");
    PAS_X    = lireChampEsp(msg, "PX=");
    PAS_Y    = lireChampEsp(msg, "PY=");
    CIBLE1_X = lireChampEsp(msg, "C1X=");
    CIBLE1_Y = lireChampEsp(msg, "C1Y=");
    CIBLE2_X = lireChampEsp(msg, "C2X=");
    CIBLE2_Y = lireChampEsp(msg, "C2Y=");
    CIBLE3_X = lireChampEsp(msg, "C3X=");
    CIBLE3_Y = lireChampEsp(msg, "C3Y=");
    envoyerParamsESP();   // accuse reception : renvoie les valeurs appliquees
    return true;
  }
  return false;
}

void ecouterESP32() {
  char msg[160];
  if (!lireLigneESP(msg, sizeof(msg))) return;

  // Commande de la page web (homing / calibration / variables) : pas une mesure
  if (traiterCommandeWeb(msg)) return;

  // Affichage ligne 4 (comportement d'origine)
  if (strncmp(msg, "DX:", 3) == 0) {
    float dx = atof(msg + 3);
    char dxBuf[8];
    dtostrf(dx, 5, 2, dxBuf);
    snprintf(line4Buf, sizeof(line4Buf), "DX:%s mm        ", dxBuf);
  } else if (strcmp(msg, "NO_LINE") == 0) {
    snprintf(line4Buf, sizeof(line4Buf), "DX: HORS ZONE       ");
  }
  rafraichirLigne4();

  // Reponse a une mesure en attente ?
  if (mesure.enAttente) {
    if (strncmp(msg, mesure.entete, 3) == 0) {
      mesure.valeur    = atof(msg + 3);   // s'arrete au ';' eventuel (champs S:/N:)
      mesure.ok        = true;
      mesure.enAttente = false;
      mesure.terminee  = true;
      tempoAnnuler(mesure.timeout);
    } else if (strcmp(msg, "NO_LINE") == 0) {
      mesure.valeur    = 0.0f;
      mesure.ok        = false;
      mesure.enAttente = false;
      mesure.terminee  = true;
      tempoAnnuler(mesure.timeout);
    }
  }
}
