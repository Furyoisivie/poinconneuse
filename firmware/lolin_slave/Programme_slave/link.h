#pragma once
// ============================================================
// link.h — liaison UART avec la Raspberry Pi
// ------------------------------------------------------------
// - Lecture non bloquante, resynchronisation sur '$', octets parasites ignores.
// - Heartbeat : HB -> ST,... (etat fourni par machine.h).
// - Anti-doublon : une commande renvoyee (meme seq) n'est pas executee deux
//   fois, la reponse precedente est renvoyee (le JOG, idempotent, est exclu).
// - Sans trame valide pendant LINK_TIMEOUT_MS : machine en defaut LINK,
//   LED eteinte, EV,LINKLOST.
// ============================================================

void linkInit();          // port serie, LED, EV,BOOT,<version>
void linkReadSerial();    // a appeler a chaque tour de boucle
void linkCheckTimeout();  // a appeler a chaque tour de boucle
