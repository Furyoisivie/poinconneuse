// ============================================================
// Slave de la poinconneuse — UART 115200 bauds vers la Raspberry Pi, protocole v2.
//
// Cartes (choix automatique d'apres la carte selectionnee, voir config.h) :
//   Arduino UNO + CNC Shield V3 : machine reelle (SLAVE_SIMULATION = 0)
//   LOLIN D1 mini / ESP8266     : prototype, axes, fins de course et arret
//                                 d'urgence simules (SLAVE_SIMULATION = 1)
//
// Modules :
//   config.h                 reglages (vitesses, course, delais, broches)
//   protocol.h / .cpp        trames $seq,CMD,...*CRC, CRC-8
//   link.h / .cpp            lecture UART, heartbeat, anti-doublon, perte de liaison
//   machine.h / .cpp         etat machine et commandes (detail du protocole)
//   motion.h + motion_*.cpp  mouvements des axes (stepper : STEP/DIR, sim : simulation)
//   io.h + io_*.cpp          fins de course, arret d'urgence (cncshield : reel, sim : simulation)
// ============================================================

#include "config.h"
#include "io.h"
#include "link.h"
#include "machine.h"
#include "motion.h"

void setup() {
  ioInit();
  motionInit();
  linkInit();
}

void loop() {
  linkReadSerial();
  ioUpdate();
  machineUpdate();
  linkCheckTimeout();
}
