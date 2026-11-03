#pragma once
#include <Arduino.h>
#include <string.h>
#include <stdlib.h>
#include "config.h"

// =====================================================================
//  LIAISON SERIE AVEC L'ARDUINO (UART2, jamais bloquante)
//
//  Commandes recues : "MODE_X" / "MEASURE_X"  -> mesure ligne verticale
//                     "MODE_Y" / "MEASURE_Y"  -> mesure ligne horizontale
//                     "PARAMS:XS=..;..;C3Y=.." -> variables de depart + cibles
//                     "POS:X=..;Y=.."          -> position courante
//  Reponses envoyees : "DX:1.234;S:0.006;N:9" / "DY:..." / "NO_LINE"
//
//  Commandes emises par la page web (l'ESP agit comme telecommande) :
//                     "HOME" / "CALIB" / "GETPARAMS" / "GETPOS"
//                     "SET:XS=..;YS=..;PX=..;PY=..;C1X=..;..;C3Y=.."
// =====================================================================

HardwareSerial SerialArduino(2);

char    cmdBuf[192];
uint8_t cmdLen = 0;

// Variables de depart de la matrice + cibles de calibration, telles que
// connues cote ESP. Source de verite = Arduino/config.h ; rafraichies par la
// reponse "PARAMS:" a la commande GETPARAMS. Les valeurs ci-dessous ne servent
// que de repli tant que l'Arduino n'a pas repondu (recus == false).
struct ParamsMatrice {
  float xStart, yStart, pasX, pasY;
  float c1x, c1y, c2x, c2y, c3x, c3y;   // cibles 1/2/3 (X,Y) en mm
  bool  recus;
};

ParamsMatrice paramsMatrice = {
  1.28f, -8.75f, 8.9565f, 7.133f,
  11.93f, -0.5f, 5.8f, -5.758f, 141.0f, -5.758f,
  false
};

// Position courante de la machine (rafraichie par la reponse "POS:")
struct PositionMachine {
  float x;
  float y;
  bool  recue;
};

PositionMachine positionMachine = { 0.0f, 0.0f, false };

void liaisonArduinoInit() {
  SerialArduino.begin(ARDUINO_BAUD, SERIAL_8N1, RX_PIN, TX_PIN);
}

// Accumule les octets recus ; retourne true quand une ligne complete est prete
bool lireCommande(char* ligne, size_t taille) {
  while (SerialArduino.available() > 0) {
    char c = SerialArduino.read();
    if (c == '\n') {
      cmdBuf[cmdLen] = '\0';
      strncpy(ligne, cmdBuf, taille - 1);
      ligne[taille - 1] = '\0';
      cmdLen = 0;
      return true;
    }
    if (c == '\r') continue;
    if (cmdLen < sizeof(cmdBuf) - 1) cmdBuf[cmdLen++] = c;
  }
  return false;
}

void envoyerNoLine() {
  SerialArduino.println("NO_LINE");
}

// "DX:1.234;S:0.006;N:9" -> toFloat() cote Arduino s'arrete au ';'
void envoyerMesure(bool vertical, float deltaMm, float ecartType, int nbValides) {
  SerialArduino.print(vertical ? "DX:" : "DY:");
  SerialArduino.print(deltaMm, 3);
  SerialArduino.print(";S:");
  SerialArduino.print(ecartType, 3);
  SerialArduino.print(";N:");
  SerialArduino.println(nbValides);
}

// ---------------------------------------------------------------------
//  COMMANDES ENVOYEES A L'ARDUINO DEPUIS LA PAGE WEB
// ---------------------------------------------------------------------
void envoyerHoming()      { SerialArduino.println("HOME"); }
void envoyerCalibration() { SerialArduino.println("CALIB"); }
void demanderParams()     { SerialArduino.println("GETPARAMS"); }
void demanderPosition()   { SerialArduino.println("GETPOS"); }

// Envoie les valeurs courantes de paramsMatrice a l'Arduino ("SET:...").
// (Le formulaire web met a jour paramsMatrice avant d'appeler cette fonction.)
void envoyerParams() {
  SerialArduino.print("SET:XS=");  SerialArduino.print(paramsMatrice.xStart, 4);
  SerialArduino.print(";YS=");     SerialArduino.print(paramsMatrice.yStart, 4);
  SerialArduino.print(";PX=");     SerialArduino.print(paramsMatrice.pasX, 4);
  SerialArduino.print(";PY=");     SerialArduino.print(paramsMatrice.pasY, 4);
  SerialArduino.print(";C1X=");    SerialArduino.print(paramsMatrice.c1x, 4);
  SerialArduino.print(";C1Y=");    SerialArduino.print(paramsMatrice.c1y, 4);
  SerialArduino.print(";C2X=");    SerialArduino.print(paramsMatrice.c2x, 4);
  SerialArduino.print(";C2Y=");    SerialArduino.print(paramsMatrice.c2y, 4);
  SerialArduino.print(";C3X=");    SerialArduino.print(paramsMatrice.c3x, 4);
  SerialArduino.print(";C3Y=");    SerialArduino.println(paramsMatrice.c3y, 4);
  paramsMatrice.recus = true;
}

// Lit un champ "cle=valeur" dans une trame ("XS=1.28;..." -> 1.28)
float lireChampParam(const char* trame, const char* cle) {
  const char* p = strstr(trame, cle);
  return p ? atof(p + strlen(cle)) : 0.0f;
}

// "PARAMS:XS=..;..;C3Y=.." -> met a jour paramsMatrice. true si traite.
bool traiterReponseParams(const char* msg) {
  if (strncmp(msg, "PARAMS:", 7) != 0) return false;
  paramsMatrice.xStart = lireChampParam(msg, "XS=");
  paramsMatrice.yStart = lireChampParam(msg, "YS=");
  paramsMatrice.pasX   = lireChampParam(msg, "PX=");
  paramsMatrice.pasY   = lireChampParam(msg, "PY=");
  paramsMatrice.c1x    = lireChampParam(msg, "C1X=");
  paramsMatrice.c1y    = lireChampParam(msg, "C1Y=");
  paramsMatrice.c2x    = lireChampParam(msg, "C2X=");
  paramsMatrice.c2y    = lireChampParam(msg, "C2Y=");
  paramsMatrice.c3x    = lireChampParam(msg, "C3X=");
  paramsMatrice.c3y    = lireChampParam(msg, "C3Y=");
  paramsMatrice.recus  = true;
  return true;
}

// "POS:X=..;Y=.." -> met a jour positionMachine. true si traite.
bool traiterReponsePosition(const char* msg) {
  if (strncmp(msg, "POS:", 4) != 0) return false;
  positionMachine.x     = lireChampParam(msg, "X=");
  positionMachine.y     = lireChampParam(msg, "Y=");
  positionMachine.recue = true;
  return true;
}
