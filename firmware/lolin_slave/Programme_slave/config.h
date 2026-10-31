#pragma once
// ============================================================
// config.h — reglages du slave (seul fichier partage par tous les modules)
// ============================================================
#include <Arduino.h>

// 1 = prototype LOLIN : axes, fins de course et arret d'urgence simules
//     (motion_sim.cpp, io_sim.cpp).
// 0 = carte reelle : fournir motion_*.cpp et io_*.cpp pour le materiel.
#define SLAVE_SIMULATION 1

// Version du protocole : identique a PROTOCOL_VERSION de pi/protocol.py.
const uint8_t PROTOCOL_VERSION = 2;
const char FIRMWARE_NAME[] = "lolin-proto";

// ---- Liaison serie ----
const unsigned long SERIAL_BAUDRATE = 115200;
const size_t MAX_LINE_LENGTH = 64;
const size_t MAX_FIELDS = 6;

const unsigned long LINK_TIMEOUT_MS = 400;          // 4 heartbeats manques
const unsigned long JOG_TIMEOUT_MS = 300;           // 3 JOG manques
const unsigned long PARTIAL_LINE_TIMEOUT_MS = 50;   // ligne incomplete abandonnee
const unsigned long DEDUP_WINDOW_MS = 2000;         // memoire des seq deja traites

// ---- Axes ----
const int AXIS_COUNT = 2;                           // 0 = X, 1 = Y
const long MAX_MOVE_UM = 1000000L;                  // 1 m par MOVE
// Course utile de chaque axe apres prise d'origine, en um (A AJUSTER a la machine).
const long AXIS_MAX_UM[AXIS_COUNT] = {200000L, 200000L};
// Vitesses en um/ms (= mm/s).
const long JOG_SPEED = 5;
const long MOVE_SPEED = 10;
const long HOME_SPEED = 20;
// Apres contact du fin de course mini, recul jusqu'a la position 0.
const long HOME_PULLOFF_UM = 1000L;

// ---- Broches ----
// LED integree du D1 mini (GPIO2, active a l'etat bas) :
// allumee = liaison OK, eteinte = liaison perdue / jamais etablie.
const uint8_t LINK_LED_PIN = LED_BUILTIN;
