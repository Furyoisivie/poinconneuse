
#include <Arduino.h>
#include <stdlib.h>
#include <string.h>

// ============================================================
// LOLIN D1 MINI / ESP8266 — prototype du slave (cible : STM32)
// UART : 115200 bauds
// IMPORTANT : aucun moteur n'est commande par ce programme.
//
// PROTOCOLE (texte, une trame par ligne) :
//   $<seq>,<CMD>[,<arg>...]*<CRC>\n
//   - seq : 1..255 (0 = message spontane du slave)
//   - CRC : CRC-8 (poly 0x07, init 0x00) des octets entre '$' et '*',
//           en 2 chiffres hexadecimaux majuscules.
//
//   Pi -> slave                Reponse (meme seq)
//   HB                         ST,<etat>,<jog>      heartbeat, toutes les 100 ms
//   JOG,<X+|X-|Y+|Y->          ACK                  a renvoyer toutes les 100 ms
//   JOGSTOP                    ACK
//   STOP                       ACK                  prioritaire
//   MOVE,<dir>,<um>            ACK | NAK,<code>     distance entiere en um
//   HOME                       ACK
//   erreur                     NAK,<CRC|FMT|ARG|RANGE|UNK|LEN>
//
//   Messages spontanes (seq 0) : EV,LINKLOST  EV,JOGTIMEOUT  EV,BOOT
//
// SECURITE :
//   - Jog "homme mort" : sans JOG recu pendant JOG_TIMEOUT_MS, l'axe s'arrete.
//   - Liaison : sans trame valide pendant LINK_TIMEOUT_MS, tout s'arrete.
//   - Une commande renvoyee (meme seq) n'est pas executee deux fois.
// ============================================================

const unsigned long SERIAL_BAUDRATE = 115200;
const size_t MAX_LINE_LENGTH = 64;
const size_t MAX_FIELDS = 6;
const long MAX_MOVE_UM = 1000000L;  // 1 m

const unsigned long LINK_TIMEOUT_MS = 400;          // 4 heartbeats manques
const unsigned long JOG_TIMEOUT_MS = 300;           // 3 JOG manques
const unsigned long PARTIAL_LINE_TIMEOUT_MS = 50;   // ligne incomplete abandonnee
const unsigned long DEDUP_WINDOW_MS = 2000;         // memoire des seq deja traites

// LED integree du D1 mini (GPIO2, active a l'etat bas) :
// allumee = liaison OK, eteinte = liaison perdue / jamais etablie.
const uint8_t LINK_LED_PIN = LED_BUILTIN;

// ------------------------------------------------------------
// Etat
// ------------------------------------------------------------
enum MachineState { ST_IDLE, ST_JOG, ST_FAULT };

MachineState machineState = ST_IDLE;
char jogDirection[3] = "";
unsigned long lastJogMs = 0;

bool linkUp = false;
unsigned long lastFrameMs = 0;

char inputBuffer[MAX_LINE_LENGTH];
size_t inputLength = 0;
bool lineOverflow = false;
unsigned long lastByteMs = 0;

// Dernieres commandes executees, pour ne pas rejouer un MOVE renvoye.
struct DedupEntry {
  uint8_t seq;
  unsigned long atMs;
  char reply[24];
};
const size_t DEDUP_SIZE = 8;
DedupEntry dedup[DEDUP_SIZE];
size_t dedupNext = 0;

// ------------------------------------------------------------
// CRC-8 (poly 0x07, init 0x00) — identique a pi/protocol.py
// ------------------------------------------------------------
uint8_t crc8(const char* data, size_t len) {
  uint8_t crc = 0;
  for (size_t i = 0; i < len; i++) {
    crc ^= (uint8_t)data[i];
    for (uint8_t b = 0; b < 8; b++) {
      crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x07) : (uint8_t)(crc << 1);
    }
  }
  return crc;
}

// ------------------------------------------------------------
// Emission d'une trame : $<seq>,<body>*<CRC>\n
// ------------------------------------------------------------
void sendFrame(uint8_t seq, const char* body) {
  char payload[MAX_LINE_LENGTH];
  int n = snprintf(payload, sizeof(payload), "%u,%s", seq, body);
  if (n <= 0 || (size_t)n >= sizeof(payload)) {
    return;
  }
  char frame[MAX_LINE_LENGTH + 8];
  snprintf(frame, sizeof(frame), "$%s*%02X\n", payload, crc8(payload, (size_t)n));
  Serial.print(frame);
}

const char* stateName() {
  switch (machineState) {
    case ST_JOG:   return "JOG";
    case ST_FAULT: return "FAULT";
    default:       return "IDLE";
  }
}

bool isValidDirection(const char* direction) {
  return strcmp(direction, "X+") == 0 ||
         strcmp(direction, "X-") == 0 ||
         strcmp(direction, "Y+") == 0 ||
         strcmp(direction, "Y-") == 0;
}

// ------------------------------------------------------------
// Arret de tout mouvement (STOP, perte de liaison, homme mort)
// ------------------------------------------------------------
void stopAllMotion() {
  jogDirection[0] = '\0';
  if (machineState == ST_JOG) {
    machineState = ST_IDLE;
  }
  // Aucun moteur n'est commande ici : a remplacer par l'arret reel
  // (desactivation des impulsions STEP / broche EN des TMC2209).
}

// ------------------------------------------------------------
// Anti-doublon
// ------------------------------------------------------------
const char* findDedup(uint8_t seq) {
  unsigned long now = millis();
  for (size_t i = 0; i < DEDUP_SIZE; i++) {
    if (dedup[i].seq == seq && dedup[i].seq != 0 &&
        now - dedup[i].atMs < DEDUP_WINDOW_MS) {
      return dedup[i].reply;
    }
  }
  return nullptr;
}

void rememberDedup(uint8_t seq, const char* reply) {
  DedupEntry& e = dedup[dedupNext];
  e.seq = seq;
  e.atMs = millis();
  strncpy(e.reply, reply, sizeof(e.reply) - 1);
  e.reply[sizeof(e.reply) - 1] = '\0';
  dedupNext = (dedupNext + 1) % DEDUP_SIZE;
}

// ------------------------------------------------------------
// Execution d'une commande valide. Remplit reply ("ACK", "NAK,ARG"...).
// ------------------------------------------------------------
void executeCommand(char** fields, size_t count, char* reply, size_t replySize) {
  const char* cmd = fields[1];

  if (strcmp(cmd, "STOP") == 0 || strcmp(cmd, "JOGSTOP") == 0) {
    stopAllMotion();
    snprintf(reply, replySize, "ACK");
    return;
  }

  if (strcmp(cmd, "JOG") == 0) {
    if (count != 3 || !isValidDirection(fields[2])) {
      snprintf(reply, replySize, "NAK,ARG");
      return;
    }
    strncpy(jogDirection, fields[2], sizeof(jogDirection) - 1);
    jogDirection[sizeof(jogDirection) - 1] = '\0';
    lastJogMs = millis();
    machineState = ST_JOG;
    snprintf(reply, replySize, "ACK");
    return;
  }

  if (strcmp(cmd, "MOVE") == 0) {
    if (count != 4 || !isValidDirection(fields[2])) {
      snprintf(reply, replySize, "NAK,ARG");
      return;
    }
    char* end = nullptr;
    long um = strtol(fields[3], &end, 10);
    if (end == fields[3] || *end != '\0') {
      snprintf(reply, replySize, "NAK,ARG");
      return;
    }
    if (um <= 0 || um > MAX_MOVE_UM) {
      snprintf(reply, replySize, "NAK,RANGE");
      return;
    }
    stopAllMotion();
    // Simulation : deplacement de <um> micrometres dans fields[2].
    snprintf(reply, replySize, "ACK");
    return;
  }

  if (strcmp(cmd, "HOME") == 0) {
    stopAllMotion();
    // Simulation : prise d'origine.
    snprintf(reply, replySize, "ACK");
    return;
  }

  snprintf(reply, replySize, "NAK,UNK");
}

// ------------------------------------------------------------
// Decodage d'une ligne recue
// ------------------------------------------------------------
void processLine(char* line, size_t len) {
  // Format : $payload*HH
  if (len < 5 || line[0] != '$' || line[len - 3] != '*') {
    sendFrame(0, "NAK,FMT");
    return;
  }

  char* payload = line + 1;
  size_t payloadLen = len - 4;
  char* crcText = line + len - 2;
  char* end = nullptr;
  long received = strtol(crcText, &end, 16);
  if (end != crcText + 2 || received != crc8(payload, payloadLen)) {
    sendFrame(0, "NAK,CRC");
    return;
  }
  payload[payloadLen] = '\0';

  // Decoupe en champs separes par des virgules.
  char* fields[MAX_FIELDS];
  size_t count = 0;
  char* p = payload;
  while (count < MAX_FIELDS) {
    fields[count++] = p;
    char* comma = strchr(p, ',');
    if (comma == nullptr) break;
    *comma = '\0';
    p = comma + 1;
  }
  if (count < 2) {
    sendFrame(0, "NAK,FMT");
    return;
  }

  long seqValue = strtol(fields[0], &end, 10);
  if (end == fields[0] || *end != '\0' || seqValue < 1 || seqValue > 255) {
    sendFrame(0, "NAK,FMT");
    return;
  }
  uint8_t seq = (uint8_t)seqValue;

  // Trame valide : la Pi est vivante.
  lastFrameMs = millis();
  if (!linkUp) {
    linkUp = true;
    if (machineState == ST_FAULT) {
      machineState = ST_IDLE;
    }
    digitalWrite(LINK_LED_PIN, LOW);
  }

  // Heartbeat : renvoie l'etat, sans memoire anti-doublon.
  if (strcmp(fields[1], "HB") == 0) {
    char body[32];
    snprintf(body, sizeof(body), "ST,%s,%s", stateName(),
             jogDirection[0] ? jogDirection : "-");
    sendFrame(seq, body);
    return;
  }

  // Commande deja executee (renvoi de la Pi car l'ACK s'est perdu) :
  // on renvoie la meme reponse sans la rejouer. Le JOG est idempotent.
  if (strcmp(fields[1], "JOG") != 0) {
    const char* previous = findDedup(seq);
    if (previous != nullptr) {
      sendFrame(seq, previous);
      return;
    }
  }

  char reply[24];
  executeCommand(fields, count, reply, sizeof(reply));
  if (strcmp(fields[1], "JOG") != 0) {
    rememberDedup(seq, reply);
  }
  sendFrame(seq, reply);
}

// ------------------------------------------------------------
// Lecture UART non bloquante
// ------------------------------------------------------------
void readSerial() {
  if ((inputLength > 0 || lineOverflow) &&
      millis() - lastByteMs >= PARTIAL_LINE_TIMEOUT_MS) {
    inputLength = 0;
    lineOverflow = false;
  }

  while (Serial.available() > 0) {
    uint8_t raw = (uint8_t)Serial.read();
    char received = (char)raw;
    lastByteMs = millis();

    if (received == '\r') {
      continue;
    }

    if (received == '\n') {
      if (lineOverflow) {
        sendFrame(0, "NAK,LEN");
      } else if (inputLength > 0) {
        inputBuffer[inputLength] = '\0';
        processLine(inputBuffer, inputLength);
      }
      inputLength = 0;
      lineOverflow = false;
      continue;
    }

    // Debut de trame : on repart de zero (resynchronisation apres parasite).
    if (received == '$') {
      inputLength = 0;
      lineOverflow = false;
    }

    // Octets parasites (bruit, demarrage de la Pi) : ignores.
    if (raw < 0x20 || raw > 0x7E) {
      continue;
    }

    if (!lineOverflow) {
      if (inputLength < MAX_LINE_LENGTH - 1) {
        inputBuffer[inputLength++] = received;
      } else {
        lineOverflow = true;
      }
    }
  }
}

// ------------------------------------------------------------
// Surveillance : liaison et homme mort
// ------------------------------------------------------------
void checkTimeouts() {
  unsigned long now = millis();

  if (machineState == ST_JOG && now - lastJogMs >= JOG_TIMEOUT_MS) {
    stopAllMotion();
    sendFrame(0, "EV,JOGTIMEOUT");
  }

  if (linkUp && now - lastFrameMs >= LINK_TIMEOUT_MS) {
    linkUp = false;
    digitalWrite(LINK_LED_PIN, HIGH);
    stopAllMotion();
    machineState = ST_FAULT;
    sendFrame(0, "EV,LINKLOST");
  }
}

// ------------------------------------------------------------
// INITIALISATION
// ------------------------------------------------------------
void setup() {
  pinMode(LINK_LED_PIN, OUTPUT);
  digitalWrite(LINK_LED_PIN, HIGH);

  Serial.begin(SERIAL_BAUDRATE);
  memset(dedup, 0, sizeof(dedup));

  // Le bootloader ESP8266 envoie des octets parasites au demarrage : un LF
  // termine cette ligne "poubelle" cote Pi avant la premiere vraie trame.
  Serial.print('\n');
  sendFrame(0, "EV,BOOT");
}

// ------------------------------------------------------------
// BOUCLE PRINCIPALE
// ------------------------------------------------------------
void loop() {
  readSerial();
  checkTimeouts();
}
