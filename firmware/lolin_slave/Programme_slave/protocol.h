#pragma once
// ============================================================
// protocol.h — format des trames (identique a pi/protocol.py)
// ------------------------------------------------------------
//   $<seq>,<CMD>[,<arg>...]*<CRC>\n
//   - seq : 1..255 (0 = message spontane du slave)
//   - CRC : CRC-8 (poly 0x07, init 0x00) des octets entre '$' et '*',
//           en 2 chiffres hexadecimaux majuscules.
// Les commandes et reponses sont decrites dans machine.h.
// ============================================================
#include <Arduino.h>

uint8_t crc8(const char* data, size_t len);

// Envoie $<seq>,<body>*<CRC>\n
void sendFrame(uint8_t seq, const char* body);

// Envoie EV,<name>,<seq> (fin ou interruption d'un MOVE/HOME).
void sendEvent(const char* name, uint8_t seq);

// Decode en place une ligne "$payload*HH" (sans le \n) et la decoupe en
// champs : fields[0] = seq, fields[1] = commande, puis les arguments.
// Renvoie nullptr si la trame est valide, sinon le code d'erreur a renvoyer
// dans un NAK ("FMT" ou "CRC").
const char* decodeFrame(char* line, size_t len, uint8_t* seq,
                        char** fields, size_t maxFields, size_t* count);
