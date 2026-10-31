// ============================================================
// Slave de la poinconneuse — prototype LOLIN D1 MINI / ESP8266 (cible : STM32)
// UART 115200 bauds vers la Raspberry Pi, protocole v2.
//
// IMPORTANT : version prototype. Avec SLAVE_SIMULATION = 1 (config.h), aucun
// moteur n'est commande : axes, fins de course et arret d'urgence sont simules.
//
// Modules :
//   config.h                 reglages (vitesses, course, delais, broches)
//   protocol.h / .cpp        trames $seq,CMD,...*CRC, CRC-8
//   link.h / .cpp            lecture UART, heartbeat, anti-doublon, perte de liaison
//   machine.h / .cpp         etat machine et commandes (detail du protocole)
//   motion.h + motion_*.cpp  mouvements des axes (motion_sim.cpp : simulation)
//   io.h + io_*.cpp          fins de course, arret d'urgence (io_sim.cpp : simulation)
//
// Pour le STM32 : ecrire motion_tmc2209.cpp et io_stm32.cpp (memes .h),
// passer SLAVE_SIMULATION a 0 ; protocole, liaison et etat machine ne changent pas.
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
  machineUpdate();
  linkCheckTimeout();
}
