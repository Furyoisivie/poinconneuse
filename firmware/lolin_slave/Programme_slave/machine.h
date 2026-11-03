#pragma once
// ============================================================
// machine.h — etat machine du slave
// ------------------------------------------------------------
//   Pi -> slave                Reponse (meme seq)
//   HB                         ST,<etat>,<jog>,<origine 0|1>,<x_um>,<y_um>,<defaut>
//   VER                        ACK,<version protocole>,<nom firmware>
//   JOG,<X+|X-|Y+|Y->          ACK | NAK,<BUSY|FAULT|LIMIT>   a renvoyer toutes les 100 ms
//   JOGSTOP                    ACK
//   STOP                       ACK                  prioritaire, toujours accepte
//   MOVE,<dir>,<um>            ACK | NAK,<RANGE|BUSY|FAULT|NOHOME|LIMIT>
//   HOME                       ACK | NAK,<BUSY|FAULT>
//   RESET                      ACK | NAK,ESTOP      acquitte un defaut
//   UNHOME                     ACK                  arret, origine effacee, drivers
//                                                   coupes (arret / redemarrage de la Pi)
//   erreur                     NAK,<CRC|FMT|ARG|UNK|LEN>
//
//   ACK d'un MOVE/HOME = commande acceptee, le mouvement commence.
//   Sa fin est signalee par EV,DONE,<seq> ou EV,ABORTED,<seq>.
//
//   Messages spontanes (seq 0) :
//     EV,BOOT,<version>   EV,LINKLOST   EV,JOGTIMEOUT   EV,SOFTLIMIT
//     EV,DONE,<seq>   EV,ABORTED,<seq>   EV,FAULT,<LIMIT|ESTOP|HOME>
//
// ETATS :
//   IDLE -> JOG (JOG) -> IDLE (JOGSTOP, STOP, homme mort, limite logicielle)
//   IDLE -> MOVING (MOVE, origine faite) -> IDLE (arrivee, STOP)
//   IDLE -> HOMING (HOME) -> IDLE, origine faite. X puis Y : approche rapide
//   du fin de course mini, recul, approche lente, degagement jusqu'au
//   relachement, puis deplacement vers HOME_END_UM (config.h).
//   tout etat -> FAULT : liaison perdue (LINK), fin de course touchee hors
//   prise d'origine (LIMIT), arret d'urgence (ESTOP), fin de course
//   introuvable pendant la prise d'origine (HOME).
//   FAULT LINK s'efface seul au retour de la liaison ; les autres defauts
//   demandent un RESET (refuse tant que l'arret d'urgence est enfonce).
//
// SECURITE :
//   - Un seul mouvement a la fois : JOG/MOVE/HOME refuses (BUSY) pendant un autre.
//   - MOVE refuse tant que la prise d'origine n'est pas faite (NOHOME).
//   - Origine faite : MOVE et JOG limites a la course utile (AXIS_MIN_UM..AXIS_MAX_UM).
//   - MOVE vers le moins : rattrapage de jeu (depassement de BACKLASH_UM).
//   - Defaut (sauf LINK) : drivers coupes, nouvelle origine necessaire.
//   - Jog "homme mort" : sans JOG recu pendant JOG_TIMEOUT_MS, l'axe s'arrete.
// ============================================================
#include <Arduino.h>

// A appeler a chaque tour de boucle : avancement des mouvements, arret
// d'urgence, homme mort du jog.
void machineUpdate();

// Execute une commande valide (fields[1] = commande) et remplit reply
// ("ACK", "NAK,BUSY"...).
void machineExecute(uint8_t seq, char** fields, size_t count, char* reply, size_t replySize);

// Corps de la reponse au heartbeat : ST,<etat>,<jog>,<origine>,<x>,<y>,<defaut>
void machineFormatStatus(char* body, size_t size);

// Appeles par link.cpp a la perte / au retour de la liaison.
void machineLinkLost();
void machineLinkRestored();
