#include "link.h"

#include <string.h>

#include "config.h"
#include "machine.h"
#include "protocol.h"

static bool linkUp = false;

static void setLinkLed(bool on) {
  if (LINK_LED_ENABLED) {
    digitalWrite(LINK_LED_PIN, on ? LINK_LED_ON : !LINK_LED_ON);
  }
}
static unsigned long lastFrameMs = 0;

static char inputBuffer[MAX_LINE_LENGTH];
static size_t inputLength = 0;
static bool lineOverflow = false;
static unsigned long lastByteMs = 0;

// Dernieres commandes executees, pour ne pas rejouer un MOVE renvoye.
struct DedupEntry {
  uint8_t seq;
  unsigned long atMs;
  char reply[24];
};
static const size_t DEDUP_SIZE = 8;
static DedupEntry dedup[DEDUP_SIZE];
static size_t dedupNext = 0;

// ------------------------------------------------------------
// Anti-doublon
// ------------------------------------------------------------
static const char* findDedup(uint8_t seq) {
  unsigned long now = millis();
  for (size_t i = 0; i < DEDUP_SIZE; i++) {
    if (dedup[i].seq == seq && dedup[i].seq != 0 &&
        now - dedup[i].atMs < DEDUP_WINDOW_MS) {
      return dedup[i].reply;
    }
  }
  return nullptr;
}

static void rememberDedup(uint8_t seq, const char* reply) {
  DedupEntry& e = dedup[dedupNext];
  e.seq = seq;
  e.atMs = millis();
  strncpy(e.reply, reply, sizeof(e.reply) - 1);
  e.reply[sizeof(e.reply) - 1] = '\0';
  dedupNext = (dedupNext + 1) % DEDUP_SIZE;
}

// ------------------------------------------------------------
// Traitement d'une ligne recue
// ------------------------------------------------------------
static void processLine(char* line, size_t len) {
  uint8_t seq = 0;
  char* fields[MAX_FIELDS];
  size_t count = 0;
  const char* error = decodeFrame(line, len, &seq, fields, MAX_FIELDS, &count);
  if (error != nullptr) {
    char body[12];
    snprintf(body, sizeof(body), "NAK,%s", error);
    sendFrame(0, body);
    return;
  }

  // Trame valide : la Pi est vivante.
  lastFrameMs = millis();
  if (!linkUp) {
    linkUp = true;
    machineLinkRestored();
    setLinkLed(true);
  }

  // Heartbeat : renvoie l'etat, sans memoire anti-doublon.
  if (strcmp(fields[1], "HB") == 0) {
    char body[48];
    machineFormatStatus(body, sizeof(body));
    sendFrame(seq, body);
    return;
  }

  // Commande deja executee (renvoi de la Pi car l'ACK s'est perdu) :
  // on renvoie la meme reponse sans la rejouer. Le JOG est idempotent.
  bool isJog = strcmp(fields[1], "JOG") == 0;
  if (!isJog) {
    const char* previous = findDedup(seq);
    if (previous != nullptr) {
      sendFrame(seq, previous);
      return;
    }
  }

  char reply[24];
  machineExecute(seq, fields, count, reply, sizeof(reply));
  if (!isJog) {
    rememberDedup(seq, reply);
  }
  sendFrame(seq, reply);
}

// ------------------------------------------------------------
// API
// ------------------------------------------------------------
void linkInit() {
  if (LINK_LED_ENABLED) {
    pinMode(LINK_LED_PIN, OUTPUT);
  }
  setLinkLed(false);

  Serial.begin(SERIAL_BAUDRATE);
  memset(dedup, 0, sizeof(dedup));

  // Le bootloader ESP8266 envoie des octets parasites au demarrage : un LF
  // termine cette ligne "poubelle" cote Pi avant la premiere vraie trame.
  Serial.print('\n');
  char body[16];
  snprintf(body, sizeof(body), "EV,BOOT,%u", PROTOCOL_VERSION);
  sendFrame(0, body);
}

void linkReadSerial() {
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

void linkCheckTimeout() {
  if (linkUp && millis() - lastFrameMs >= LINK_TIMEOUT_MS) {
    linkUp = false;
    setLinkLed(false);
    machineLinkLost();
    sendFrame(0, "EV,LINKLOST");
  }
}
