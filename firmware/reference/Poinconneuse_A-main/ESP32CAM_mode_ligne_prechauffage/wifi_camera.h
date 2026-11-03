#pragma once
#include <Arduino.h>
#include "config.h"

#ifdef ENABLE_WIFI

#include <WiFi.h>
#include <WebServer.h>
#include "esp_camera.h"
#include "img_converters.h"   // frame2jpg()
#include "camera.h"
#include "liaison_arduino.h"  // lien UART2 : commandes vers l'Arduino
#include "detection.h"
#include "mesure.h"           // sequence de mesure (calibration)

// =====================================================================
//  PANNEAU DE CONTROLE WEB  (option WiFi, activee par ENABLE_WIFI)
//
//  La camera diffuse son image (snapshots JPEG rafraichis par la page) et
//  la page web sert de telecommande de la poinconneuse :
//    - bouton HOMING       -> envoie "HOME"  a l'Arduino
//    - bouton CALIBRATION  -> envoie "CALIB" a l'Arduino (procedure 3 cibles)
//    - formulaire          -> envoie "SET:XS=..;YS=..;PX=..;PY=.." (variables
//                             de depart de la matrice)
//
//  Pendant une calibration, l'Arduino demande des mesures ("MODE_X"/"MODE_Y").
//  L'ESP rend alors la camera a la sequence de mesure (serviceMesure) et la
//  reprend ensuite pour le flux. Les snapshots renvoient "BUSY" le temps de
//  la mesure.
//
//  Le flux est en snapshots (et non en MJPEG continu) : le serveur reste ainsi
//  reactif aux clics des boutons au lieu de rester bloque dans le flux.
//
//    Mode AP  (WIFI_AP_MODE)  : l'ESP cree le reseau WIFI_SSID.
//    Mode STA (par defaut)    : l'ESP se connecte au reseau WIFI_SSID.
//
//    Page d'accueil : http://<ip>/        Image : http://<ip>/snapshot
//
//  wifiCameraInit()     a appeler dans setup()
//  wifiCameraService()  a appeler a chaque tour de loop()
// =====================================================================

WebServer serveurWeb(WIFI_STREAM_PORT);

// true = camera initialisee pour le flux ; false = rendue a la mesure / eteinte
static bool cameraStreamPrete = false;

#ifdef WIFI_OVERLAY_ROI
// --- DESSIN SUR LA TRAME (buffer niveaux de gris, 1 octet/pixel) ---
static inline void dessinerPixel(camera_fb_t *fb, int x, int y, uint8_t v) {
  if (x < 0 || y < 0 || x >= (int)fb->width || y >= (int)fb->height) return;
  fb->buf[y * fb->width + x] = v;
}

static void dessinerRect(camera_fb_t *fb, int x0, int y0, int x1, int y1, uint8_t v) {
  for (int x = x0; x < x1; x++) { dessinerPixel(fb, x, y0, v); dessinerPixel(fb, x, y1 - 1, v); }
  for (int y = y0; y < y1; y++) { dessinerPixel(fb, x0, y, v); dessinerPixel(fb, x1 - 1, y, v); }
}

// ROI verticale et horizontale (blanc) + croix sur l'axe du poincon (noir)
static void dessinerOverlay(camera_fb_t *fb) {
  dessinerRect(fb, ROI_V_X_START, ROI_V_Y_START, ROI_V_X_END, ROI_V_Y_END, 255);
  dessinerRect(fb, ROI_H_X_START, ROI_H_Y_START, ROI_H_X_END, ROI_H_Y_END, 255);
  int cx = (int)TARGET_X, cy = (int)TARGET_Y;
  for (int x = cx - 8; x <= cx + 8; x++) dessinerPixel(fb, x, cy, 0);
  for (int y = cy - 8; y <= cy + 8; y++) dessinerPixel(fb, cx, y, 0);
}
#endif // WIFI_OVERLAY_ROI

// --- CYCLE DE VIE DE LA CAMERA (partage entre le flux et la mesure) ---

// (Re)initialise la camera pour le flux (exposition auto)
static void demarrerCameraStream() {
  cameraSortirPowerDown();
  delay(T_ALLUMAGE_MS);
  if (cameraInitialiser()) {
    cameraExpositionAuto(true);
    cameraStreamPrete = true;
  } else {
    cameraStreamPrete = false;
  }
}

// Rend la camera a la sequence de mesure (etat "power down" attendu par
// demarrerMesure, qui la reinitialise avec son propre reglage)
static void libererCameraPourMesure() {
  if (cameraStreamPrete) {
    cameraArreter();
    cameraStreamPrete = false;
  }
}

// --- IMAGE : une capture JPEG a la demande (le navigateur la rafraichit) ---
static void handleSnapshot() {
  // Pendant une mesure (calibration), la camera est reservee : pas de capture.
  if (mesureEnCours()) { serveurWeb.send(503, "text/plain", "BUSY"); return; }

  // Reprise du flux si la camera avait ete rendue a la mesure
  if (!cameraStreamPrete) demarrerCameraStream();
  if (!cameraStreamPrete) { serveurWeb.send(503, "text/plain", "NO_CAM"); return; }

  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) { serveurWeb.send(503, "text/plain", "NO_FRAME"); return; }

#ifdef WIFI_OVERLAY_ROI
  dessinerOverlay(fb);
#endif

  uint8_t *jpgBuf = NULL;
  size_t   jpgLen = 0;
  bool ok = frame2jpg(fb, WIFI_JPEG_QUALITY, &jpgBuf, &jpgLen);
  esp_camera_fb_return(fb);
  if (!ok) { serveurWeb.send(503, "text/plain", "JPEG_ERR"); return; }

  serveurWeb.setContentLength(jpgLen);
  serveurWeb.send(200, "image/jpeg", "");
  serveurWeb.client().write(jpgBuf, jpgLen);
  free(jpgBuf);
}

// --- BOUTONS : transmettent la commande a l'Arduino ---
static void handleHome()  { envoyerHoming();      serveurWeb.send(200, "text/plain", "HOMING"); }
static void handleCalib() { envoyerCalibration(); serveurWeb.send(200, "text/plain", "CALIBRATION"); }

// --- POSITION (lecture seule) : "X;Y" en mm, interroge l'Arduino a la demande ---
static void handlePos() {
  // On ne demande pas la position pendant une mesure : la liaison Arduino est
  // en half-duplex (SoftwareSerial) et doit rester libre pour la reponse DX/DY.
  if (!mesureEnCours()) demanderPosition();
  String s = String(positionMachine.x, 2) + ";" + String(positionMachine.y, 2);
  serveurWeb.send(200, "text/plain", s);
}

// --- FORMULAIRE : variables de depart de la matrice + cibles de calibration ---
static void handleParams() {
  if (serveurWeb.hasArg("xs"))  paramsMatrice.xStart = serveurWeb.arg("xs").toFloat();
  if (serveurWeb.hasArg("ys"))  paramsMatrice.yStart = serveurWeb.arg("ys").toFloat();
  if (serveurWeb.hasArg("px"))  paramsMatrice.pasX   = serveurWeb.arg("px").toFloat();
  if (serveurWeb.hasArg("py"))  paramsMatrice.pasY   = serveurWeb.arg("py").toFloat();
  if (serveurWeb.hasArg("c1x")) paramsMatrice.c1x    = serveurWeb.arg("c1x").toFloat();
  if (serveurWeb.hasArg("c1y")) paramsMatrice.c1y    = serveurWeb.arg("c1y").toFloat();
  if (serveurWeb.hasArg("c2x")) paramsMatrice.c2x    = serveurWeb.arg("c2x").toFloat();
  if (serveurWeb.hasArg("c2y")) paramsMatrice.c2y    = serveurWeb.arg("c2y").toFloat();
  if (serveurWeb.hasArg("c3x")) paramsMatrice.c3x    = serveurWeb.arg("c3x").toFloat();
  if (serveurWeb.hasArg("c3y")) paramsMatrice.c3y    = serveurWeb.arg("c3y").toFloat();
  envoyerParams();
  // Retour a la page d'accueil (rechargee avec les nouvelles valeurs)
  serveurWeb.sendHeader("Location", "/");
  serveurWeb.send(303, "text/plain", "");
}

// Ajoute un couple <label> + <input number> pre-rempli au formulaire
static void ajouterChamp(String &html, const char* libelle, const char* nom, float valeur) {
  html += F("<label>");
  html += libelle;
  html += F("</label><input type='number' step='0.0001' name='");
  html += nom;
  html += F("' value='");
  html += String(valeur, 4);
  html += F("'>");
}

// --- PAGE D'ACCUEIL : image + position + boutons + formulaire ---
static void handleRoot() {
  // Si les variables ne sont pas encore connues, on les redemande a l'Arduino
  if (!paramsMatrice.recus) demanderParams();

  String etatParams = paramsMatrice.recus ? String("(valeurs actuelles)")
                                           : String("(valeurs par defaut)");

  String html;
  html.reserve(4200);
  html  = F("<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>Poinconneuse - Panneau de controle</title><style>"
            "body{background:#111;color:#eee;font-family:sans-serif;text-align:center;margin:0}"
            "h2{padding:8px}img{max-width:100%;height:auto;border:1px solid #444}"
            "button,input[type=submit]{font-size:1.1em;padding:10px 18px;margin:6px;"
            "border:0;border-radius:6px;background:#2d7;color:#000;cursor:pointer}"
            ".calib{background:#fb3}"
            "form{display:inline-block;text-align:left;background:#1b1b1b;padding:12px 16px;"
            "border-radius:8px;margin-top:8px}label{display:block;margin:6px 0 2px}"
            "fieldset{border:1px solid #444;border-radius:6px;margin:8px 0}"
            "input[type=number]{width:130px;padding:6px;font-size:1em}"
            "#pos{font-size:1.2em;padding:6px;color:#9cf}"
            "#msg{color:#7f7;min-height:1.2em;padding:4px}</style></head><body>"
            "<h2>Poinconneuse - Panneau de controle</h2>"
            "<img id='cam' src='/snapshot'><br>"
            "<div id='pos'>Position  X: -- mm   Y: -- mm</div>"
            "<button onclick=\"cmd('/home')\">HOMING</button>"
            "<button class='calib' onclick=\"cmd('/calib')\">CALIBRATION</button>"
            "<div id='msg'></div>"
            "<form action='/params' method='get'><b>Reglages ");
  html += etatParams;
  html += F("</b><fieldset><legend>Variables de depart de la matrice</legend>");
  ajouterChamp(html, "X_START (mm)", "xs", paramsMatrice.xStart);
  ajouterChamp(html, "Y_START (mm)", "ys", paramsMatrice.yStart);
  ajouterChamp(html, "PAS_X (mm)",   "px", paramsMatrice.pasX);
  ajouterChamp(html, "PAS_Y (mm)",   "py", paramsMatrice.pasY);
  html += F("</fieldset><fieldset><legend>Cibles de calibration</legend>");
  ajouterChamp(html, "CIBLE1_X (mm)", "c1x", paramsMatrice.c1x);
  ajouterChamp(html, "CIBLE1_Y (mm)", "c1y", paramsMatrice.c1y);
  ajouterChamp(html, "CIBLE2_X (mm)", "c2x", paramsMatrice.c2x);
  ajouterChamp(html, "CIBLE2_Y (mm)", "c2y", paramsMatrice.c2y);
  ajouterChamp(html, "CIBLE3_X (mm)", "c3x", paramsMatrice.c3x);
  ajouterChamp(html, "CIBLE3_Y (mm)", "c3y", paramsMatrice.c3y);
  html += F("</fieldset><input type='submit' value='Appliquer'></form>"
            "<script>"
            // Rafraichissement de l'image : on precharge puis on remplace (evite
            // le clignotement quand /snapshot renvoie BUSY pendant une mesure)
            "setInterval(function(){var i=new Image();"
            "i.onload=function(){document.getElementById('cam').src=i.src;};"
            "i.src='/snapshot?t='+Date.now();},400);"
            // Lecture de la position courante
            "setInterval(function(){fetch('/pos').then(function(r){return r.text();})"
            ".then(function(t){var p=t.split(';');"
            "document.getElementById('pos').textContent='Position  X: '+p[0]+' mm   Y: '+p[1]+' mm';})"
            ".catch(function(){});},800);"
            "function cmd(u){document.getElementById('msg').textContent='Envoi...';"
            "fetch(u).then(function(r){return r.text();}).then(function(t){"
            "document.getElementById('msg').textContent='Commande envoyee : '+t;})"
            ".catch(function(){document.getElementById('msg').textContent='Erreur reseau';});}"
            "</script></body></html>");
  serveurWeb.send(200, "text/html", html);
}

// --- INITIALISATION : WiFi + lien Arduino + camera + serveur web ---
void wifiCameraInit() {
  Serial.begin(115200);

  // 1. Reseau WiFi
#ifdef WIFI_AP_MODE
  WiFi.mode(WIFI_AP);
  WiFi.softAP(WIFI_SSID, WIFI_PASSWORD);
  IPAddress ip = WiFi.softAPIP();
  Serial.printf("Point d'acces \"%s\" cree.\n", WIFI_SSID);
#else
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.printf("Connexion a \"%s\"", WIFI_SSID);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print('.'); }
  Serial.println();
  IPAddress ip = WiFi.localIP();
#endif
  Serial.print("Panneau de controle : http://");
  Serial.println(ip);

  // 2. Liaison Arduino (UART2) : l'ESP peut piloter l'Arduino et mesurer
  liaisonArduinoInit();
  demanderParams();   // recupere X_START/Y_START/PAS_X/PAS_Y courants

  // 3. Camera pour le flux (rendue automatiquement a la mesure si besoin)
  demarrerCameraStream();
  if (!cameraStreamPrete) Serial.println("Echec init camera.");

  // 4. Serveur web
  serveurWeb.on("/",         handleRoot);
  serveurWeb.on("/snapshot", handleSnapshot);
  serveurWeb.on("/pos",      handlePos);
  serveurWeb.on("/home",     handleHome);
  serveurWeb.on("/calib",    handleCalib);
  serveurWeb.on("/params",   handleParams);
  serveurWeb.begin();
}

void wifiCameraService() {
  serveurWeb.handleClient();

  // L'ESP reste l'esclave de mesure de l'Arduino : on ecoute les commandes
  // MODE_X / MODE_Y (envoyees pendant une calibration) et les reponses
  // PARAMS / POS.
  char cmd[192];
  if (lireCommande(cmd, sizeof(cmd))) {
    if (!traiterReponseParams(cmd) && !traiterReponsePosition(cmd) && !mesureEnCours()) {
      if (strcmp(cmd, "MODE_X") == 0 || strcmp(cmd, "MEASURE_X") == 0) {
        libererCameraPourMesure();
        demarrerMesure(MODE_VERTICAL);
      } else if (strcmp(cmd, "MODE_Y") == 0 || strcmp(cmd, "MEASURE_Y") == 0) {
        libererCameraPourMesure();
        demarrerMesure(MODE_HORIZONTAL);
      }
    }
  }

  serviceMesure();   // inactif (M_IDLE) hors calibration
}

#endif // ENABLE_WIFI
