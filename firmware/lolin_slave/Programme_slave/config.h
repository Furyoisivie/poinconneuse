#pragma once
// ============================================================
// config.h — reglages du slave (seul fichier partage par tous les modules)
// ============================================================
#include <Arduino.h>

// 1 = prototype LOLIN : axes, fins de course et arret d'urgence simules
//     (motion_sim.cpp, io_sim.cpp).
// 0 = machine reelle : Arduino UNO + CNC Shield V3 (motion_stepper.cpp,
//     io_cncshield.cpp).
// Choisi d'apres la carte selectionnee ; forcable avec -DSLAVE_SIMULATION=0/1.
#ifndef SLAVE_SIMULATION
#if defined(ARDUINO_ARCH_AVR)
#define SLAVE_SIMULATION 0
#else
#define SLAVE_SIMULATION 1
#endif
#endif

#if !SLAVE_SIMULATION && !defined(ARDUINO_ARCH_AVR)
#error "Pilotage reel ecrit pour Arduino UNO + CNC Shield V3 (broches ci-dessous)"
#endif

// Version du protocole : identique a PROTOCOL_VERSION de pi/protocol.py.
const uint8_t PROTOCOL_VERSION = 2;
#if SLAVE_SIMULATION
const char FIRMWARE_NAME[] = "lolin-proto";
#else
const char FIRMWARE_NAME[] = "uno-cncshield";
#endif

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
// Course utile de chaque axe apres prise d'origine, en um (AXIS_MIN_UM ..
// AXIS_MAX_UM). Y descend sous 0 : 1re ligne de la grille a -8,75 mm, capteur
// relache a -10 mm. Pas de fin de course maxi sur la machine : A VERIFIER sur
// la mecanique avant usage.
const long AXIS_MIN_UM[AXIS_COUNT] = {0L, -6000L};
const long AXIS_MAX_UM[AXIS_COUNT] = {190000L, 68100L};
// Vitesses en um/s. 7 000 um/s = 5 600 pas/s : periode de pas de ~179 us,
// l'ISR Timer1 tient dedans (~50 us, 28% d'occupation). Le code de reference
// plafonnait a 2 500 um/s (demi-periode 250 us) ; le nouveau timing (CTC)
// laisse de la marge.
const long JOG_SPEED = 10000;
const long MOVE_SPEED = 10000;
// Rattrapage de jeu : un MOVE vers le moins depasse la cible de cette
// distance puis revient dessus vers le plus (X : 1 mm, Y : 0,5 mm pour
// compenser le jeu mesure ~56-80 um sur la machine).
const long BACKLASH_UM[AXIS_COUNT] = {1000L, 500L};

// ---- Prise d'origine (X puis Y, phases du code de reference) ----
// approche rapide du fin de course mini -> recul -> approche lente
// -> degagement jusqu'au relachement -> deplacement vers HOME_END_UM.
// Une pause de HOME_PAUSE_MS separe chaque phase.
const long HOME_FAST_SPEED = 7000;
const long HOME_BACKOFF_SPEED = 1250;
const long HOME_SLOW_SPEED = 625;
const long HOME_RELEASE_SPEED = 312;
const long HOME_BACKOFF_UM = 3000L;
const long HOME_SLOW_MAX_UM = 10000L;               // approche lente maxi
const long HOME_RELEASE_MAX_UM = 10000L;            // degagement maxi
const unsigned long HOME_PAUSE_MS = 100;
// Position du point de relachement du capteur dans le repere machine :
// -HOME_OFFSET_UM (X : origine au capteur, Y : capteur a -10 mm).
const long HOME_OFFSET_UM[AXIS_COUNT] = {0L, 10000L};
// Position atteinte en fin de prise d'origine (par axe).
// X file en bout de course cote +X (5 mm en dessous de la limite max)
// pour degager la zone avant le home Y.
const long HOME_END_UM[AXIS_COUNT] = {185000L, 0L};

// ---- Moteurs pas a pas (CNC Shield V3) ----
const long STEPS_PER_MM = 800;
// Rampe trapezoidale : demarrage/arret a START_SPEED, acceleration ACCEL.
// Un mouvement plus lent que START_SPEED se fait sans rampe.
const float STEPPER_START_SPEED = 800.0f;           // pas/s (1 mm/s)
const float STEPPER_ACCEL = 16000.0f;               // pas/s^2 (20 mm/s^2)

// ---- Broches ----
#if SLAVE_SIMULATION
// LED integree du D1 mini (GPIO2, active a l'etat bas) :
// allumee = liaison OK, eteinte = liaison perdue / jamais etablie.
const bool LINK_LED_ENABLED = true;
const uint8_t LINK_LED_PIN = LED_BUILTIN;
const uint8_t LINK_LED_ON = LOW;
#else
// D13 (LED du UNO) est la broche SpinDir du CNC Shield, cablee a un bouton
// sur la machine : pas de LED de liaison.
const bool LINK_LED_ENABLED = false;
const uint8_t LINK_LED_PIN = 13;
const uint8_t LINK_LED_ON = HIGH;

const uint8_t STEPPER_EN_PIN = 8;                   // actif a l'etat bas
const uint8_t STEP_PIN[AXIS_COUNT] = {2, 3};
const uint8_t DIR_PIN[AXIS_COUNT] = {5, 6};         // HIGH = sens +
const uint8_t LIMIT_MIN_PIN[AXIS_COUNT] = {9, 10};  // INPUT_PULLUP, actif a LOW
// Un changement d'etat d'un fin de course n'est pris en compte qu'apres
// ce temps stable (parasites des moteurs).
const unsigned long LIMIT_DEBOUNCE_US = 1000;
#endif
