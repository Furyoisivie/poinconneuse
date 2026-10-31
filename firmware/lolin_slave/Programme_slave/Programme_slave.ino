#include <Arduino.h>
#include <stdlib.h>
#include <string.h>

// ============================================================
// LOLIN D1 MINI / ESP8266 — prototype du slave (cible : STM32)
// UART : 115200 bauds
// IMPORTANT : aucun moteur n'est commande par ce programme. Les axes sont
// simules (position, vitesse, fins de course) dans la « couche mouvement »
// ci-dessous, seule partie a remplacer sur le STM32 (impulsions STEP/DIR
// des TMC2209, entrees fins de course et arret d'urgence).
//
// PROTOCOLE v2 (texte, une trame par ligne) :
//   $<seq>,<CMD>[,<arg>...]*<CRC>\n
//   - seq : 1..255 (0 = message spontane du slave)
//   - CRC : CRC-8 (poly 0x07, init 0x00) des octets entre '$' et '*',
//           en 2 chiffres hexadecimaux majuscules.
//
//   Pi -> slave                Reponse (meme seq)
//   HB                         ST,<etat>,<jog>,<origine 0|1>,<x_um>,<y_um>,<defaut>
//   VER                        ACK,<version protocole>,<nom firmware>
//   JOG,<X+|X-|Y+|Y->          ACK | NAK,<BUSY|FAULT|LIMIT>   a renvoyer toutes les 100 ms
//   JOGSTOP                    ACK
//   STOP                       ACK                  prioritaire, toujours accepte
//   MOVE,<dir>,<um>            ACK | NAK,<RANGE|BUSY|FAULT|NOHOME|LIMIT>
//   HOME                       ACK | NAK,<BUSY|FAULT>
//   RESET                      ACK | NAK,ESTOP      acquitte un defaut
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
//   IDLE -> HOMING (HOME) -> IDLE, origine faite
//   tout etat -> FAULT : liaison perdue (LINK), fin de course touchee hors
//   prise d'origine (LIMIT), arret d'urgence (ESTOP), fin de course
//   introuvable pendant la prise d'origine (HOME).
//   FAULT LINK s'efface seul au retour de la liaison ; les autres defauts
//   demandent un RESET (refuse tant que l'arret d'urgence est enfonce).
//
// SECURITE :
//   - Un seul mouvement a la fois : JOG/MOVE/HOME refuses (BUSY) pendant un autre.
//   - MOVE refuse tant que la prise d'origine n'est pas faite (NOHOME).
//   - Origine faite : MOVE et JOG limites a la course utile (0..AXIS_MAX_UM).
//   - Jog "homme mort" : sans JOG recu pendant JOG_TIMEOUT_MS, l'axe s'arrete.
//   - Liaison : sans trame valide pendant LINK_TIMEOUT_MS, tout s'arrete.
//   - Une commande renvoyee (meme seq) n'est pas executee deux fois.
// ============================================================

const uint8_t PROTOCOL_VERSION = 2;
const char FIRMWARE_NAME[] = "lolin-proto";

const unsigned long SERIAL_BAUDRATE = 115200;
const size_t MAX_LINE_LENGTH = 64;
const size_t MAX_FIELDS = 6;
const long MAX_MOVE_UM = 1000000L;  // 1 m

const unsigned long LINK_TIMEOUT_MS = 400;          // 4 heartbeats manques
const unsigned long JOG_TIMEOUT_MS = 300;           // 3 JOG manques
const unsigned long PARTIAL_LINE_TIMEOUT_MS = 50;   // ligne incomplete abandonnee
const unsigned long DEDUP_WINDOW_MS = 2000;         // memoire des seq deja traites

// Course utile de chaque axe apres prise d'origine, en um (A AJUSTER a la machine).
const long AXIS_MAX_UM[2] = {200000L, 200000L};
// Vitesses en um/ms (= mm/s).
const long JOG_SPEED = 5;
const long MOVE_SPEED = 10;
const long HOME_SPEED = 20;
// Apres contact du fin de course mini, recul jusqu'a la position 0.
const long HOME_PULLOFF_UM = 1000L;

// LED integree du D1 mini (GPIO2, active a l'etat bas) :
// allumee = liaison OK, eteinte = liaison perdue / jamais etablie.
const uint8_t LINK_LED_PIN = LED_BUILTIN;

// ------------------------------------------------------------
// Etat
// ------------------------------------------------------------
enum MachineState { ST_IDLE, ST_JOG, ST_MOVING, ST_HOMING, ST_FAULT };
enum FaultCode { FAULT_NONE, FAULT_LINK, FAULT_LIMIT, FAULT_ESTOP, FAULT_HOME };
enum MotionEvent { MOTION_NONE, MOTION_REACHED, MOTION_LIMIT };

MachineState machineState = ST_IDLE;
FaultCode faultCode = FAULT_NONE;
bool homed = false;

char jogDirection[3] = "";
unsigned long lastJogMs = 0;

uint8_t motionSeq = 0;     // seq du MOVE/HOME en cours (pour EV,DONE / EV,ABORTED)
uint8_t homingStep = 0;    // 0 = X cherche, 1 = X recule, 2 = Y cherche, 3 = Y recule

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

// ============================================================
// COUCHE MOUVEMENT — simulation, a remplacer sur le STM32
// ------------------------------------------------------------
// Un seul axe en mouvement a la fois, a vitesse constante.
//   motionBegin  : demarre un axe (sans cible = jusqu'a motionHalt)
//   motionHalt   : arret (STM32 : rampe de deceleration puis arret)
//   motionUpdate : a appeler a chaque tour de boucle ; signale l'arrivee
//                  ou un fin de course touche dans le sens du mouvement
//   hwLimitMin / hwLimitMax / hwEstop : entrees materielles
// ============================================================
long axisPos[2] = {0, 0};            // position connue, en um (0 au demarrage)

int8_t motionAxis = -1;              // -1 = aucun mouvement
int8_t motionDir = 0;                // +1 / -1
long motionSpeed = 0;                // um/ms
bool motionHasTarget = false;
long motionTarget = 0;
unsigned long lastMotionMs = 0;

// Simulation : position mecanique reelle, inconnue du programme avant la
// prise d'origine. Fin de course mini a 0, maxi au-dela de la course utile.
long simPhysical[2] = {30000L, 20000L};

bool hwLimitMin(int axis) {
  return simPhysical[axis] <= 0;
}

bool hwLimitMax(int axis) {
  return simPhysical[axis] >= AXIS_MAX_UM[axis] + 2 * HOME_PULLOFF_UM;
}

bool hwEstop() {
  return false;  // pas d'arret d'urgence cable sur le prototype
}

void motionBegin(int axis, int dir, long speed, bool hasTarget, long target) {
  motionAxis = (int8_t)axis;
  motionDir = (int8_t)dir;
  motionSpeed = speed;
  motionHasTarget = hasTarget;
  motionTarget = target;
  lastMotionMs = millis();
}

void motionHalt() {
  motionAxis = -1;
  motionDir = 0;
}

bool motionActive() {
  return motionAxis >= 0;
}

MotionEvent motionUpdate() {
  if (!motionActive()) {
    return MOTION_NONE;
  }
  unsigned long now = millis();
  unsigned long elapsed = now - lastMotionMs;
  if (elapsed == 0) {
    return MOTION_NONE;
  }
  lastMotionMs = now;
  if (elapsed > 50) {
    elapsed = 50;  // boucle bloquee : pas de grand saut de position
  }

  int axis = motionAxis;
  long step = motionSpeed * (long)elapsed;
  bool reached = false;
  if (motionHasTarget) {
    long remaining = labs(motionTarget - axisPos[axis]);
    if (step >= remaining) {
      step = remaining;
      reached = true;
    }
  }
  axisPos[axis] += motionDir * step;
  simPhysical[axis] += motionDir * step;

  if ((motionDir < 0 && hwLimitMin(axis)) || (motionDir > 0 && hwLimitMax(axis))) {
    return MOTION_LIMIT;
  }
  if (reached) {
    motionHalt();
    return MOTION_REACHED;
  }
  return MOTION_NONE;
}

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

void sendEvent(const char* name, uint8_t seq) {
  char body[24];
  snprintf(body, sizeof(body), "EV,%s,%u", name, seq);
  sendFrame(0, body);
}

const char* stateName() {
  switch (machineState) {
    case ST_JOG:    return "JOG";
    case ST_MOVING: return "MOVING";
    case ST_HOMING: return "HOMING";
    case ST_FAULT:  return "FAULT";
    default:        return "IDLE";
  }
}

const char* faultName() {
  switch (faultCode) {
    case FAULT_LINK:  return "LINK";
    case FAULT_LIMIT: return "LIMIT";
    case FAULT_ESTOP: return "ESTOP";
    case FAULT_HOME:  return "HOME";
    default:          return "-";
  }
}

// "X+" -> axe 0, sens +1. Renvoie false si la direction est invalide.
bool parseDirection(const char* direction, int* axis, int* dir) {
  if (strlen(direction) != 2) return false;
  if (direction[0] == 'X') *axis = 0;
  else if (direction[0] == 'Y') *axis = 1;
  else return false;
  if (direction[1] == '+') *dir = 1;
  else if (direction[1] == '-') *dir = -1;
  else return false;
  return true;
}

// ------------------------------------------------------------
// Arrets
// ------------------------------------------------------------
// Arrete tout mouvement en cours. Un MOVE/HOME interrompu est signale
// (EV,ABORTED) ; une prise d'origine interrompue laisse la machine sans origine.
void abortMotion() {
  motionHalt();
  jogDirection[0] = '\0';
  if (machineState == ST_MOVING || machineState == ST_HOMING) {
    if (machineState == ST_HOMING) {
      homed = false;
    }
    sendEvent("ABORTED", motionSeq);
  }
  if (machineState != ST_FAULT) {
    machineState = ST_IDLE;
  }
}

void enterFault(FaultCode code) {
  abortMotion();
  // Un defaut plus grave n'est pas remplace par une perte de liaison.
  if (machineState == ST_FAULT && code == FAULT_LINK) {
    return;
  }
  machineState = ST_FAULT;
  faultCode = code;
  if (code != FAULT_LINK) {
    // Fin de course percute, moteurs coupes, origine introuvable :
    // la position n'est plus fiable.
    homed = false;
    char body[24];
    snprintf(body, sizeof(body), "EV,FAULT,%s", faultName());
    sendFrame(0, body);
  }
}

// ------------------------------------------------------------
// Prise d'origine : X puis Y, chacun cherche son fin de course mini
// puis recule jusqu'a 0.
// ------------------------------------------------------------
void startHomingStep() {
  int axis = homingStep / 2;
  if (homingStep % 2 == 0) {
    // Recherche, avec une course maxi : au-dela, le fin de course est
    // considere en panne (sinon l'axe partirait en butee mecanique).
    long maxTravel = AXIS_MAX_UM[axis] + 4 * HOME_PULLOFF_UM;
    motionBegin(axis, -1, HOME_SPEED, true, axisPos[axis] - maxTravel);
  } else {
    motionBegin(axis, 1, HOME_SPEED, true, 0);
  }
}

// ------------------------------------------------------------
// Evolution des mouvements (appele a chaque tour de boucle)
// ------------------------------------------------------------
void updateMotion() {
  MotionEvent ev = motionUpdate();
  if (ev == MOTION_NONE) {
    return;
  }

  if (machineState == ST_HOMING) {
    bool seeking = homingStep % 2 == 0;
    if (ev == MOTION_LIMIT && seeking) {
      // Fin de course mini atteint : cette position vaut -HOME_PULLOFF_UM.
      motionHalt();
      axisPos[homingStep / 2] = -HOME_PULLOFF_UM;
      homingStep++;
      startHomingStep();
      return;
    }
    if (ev == MOTION_REACHED && seeking) {
      enterFault(FAULT_HOME);
      return;
    }
    if (ev == MOTION_REACHED) {
      homingStep++;
      if (homingStep < 4) {
        startHomingStep();
        return;
      }
      homed = true;
      machineState = ST_IDLE;
      sendEvent("DONE", motionSeq);
      return;
    }
  }

  if (ev == MOTION_LIMIT) {
    enterFault(FAULT_LIMIT);
    return;
  }

  // MOTION_REACHED
  if (machineState == ST_MOVING) {
    machineState = ST_IDLE;
    sendEvent("DONE", motionSeq);
  } else if (machineState == ST_JOG) {
    // Jog arrete en bout de course utile.
    jogDirection[0] = '\0';
    machineState = ST_IDLE;
    sendFrame(0, "EV,SOFTLIMIT");
  }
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
void executeCommand(uint8_t seq, char** fields, size_t count, char* reply, size_t replySize) {
  const char* cmd = fields[1];
  int axis = 0;
  int dir = 0;

  if (strcmp(cmd, "STOP") == 0) {
    abortMotion();
    snprintf(reply, replySize, "ACK");
    return;
  }

  if (strcmp(cmd, "JOGSTOP") == 0) {
    // Relachement d'un bouton de jog : n'interrompt pas un MOVE/HOME.
    if (machineState == ST_JOG) {
      abortMotion();
    }
    snprintf(reply, replySize, "ACK");
    return;
  }

  if (strcmp(cmd, "VER") == 0) {
    snprintf(reply, replySize, "ACK,%u,%s", PROTOCOL_VERSION, FIRMWARE_NAME);
    return;
  }

  if (strcmp(cmd, "RESET") == 0) {
    if (machineState == ST_FAULT) {
      if (hwEstop()) {
        snprintf(reply, replySize, "NAK,ESTOP");
        return;
      }
      machineState = ST_IDLE;
      faultCode = FAULT_NONE;
    }
    snprintf(reply, replySize, "ACK");
    return;
  }

  if (strcmp(cmd, "JOG") == 0) {
    if (count != 3 || !parseDirection(fields[2], &axis, &dir)) {
      snprintf(reply, replySize, "NAK,ARG");
      return;
    }
    if (machineState == ST_FAULT) {
      snprintf(reply, replySize, "NAK,FAULT");
      return;
    }
    if (machineState == ST_MOVING || machineState == ST_HOMING) {
      snprintf(reply, replySize, "NAK,BUSY");
      return;
    }
    if (machineState == ST_JOG && strcmp(jogDirection, fields[2]) == 0) {
      lastJogMs = millis();  // maintien du bouton
      snprintf(reply, replySize, "ACK");
      return;
    }
    // Nouveau jog (ou changement de direction).
    long limit = dir > 0 ? AXIS_MAX_UM[axis] : 0;
    bool towardSwitch = dir < 0 ? hwLimitMin(axis) : hwLimitMax(axis);
    bool atSoftLimit = homed && (dir > 0 ? axisPos[axis] >= limit : axisPos[axis] <= limit);
    if (towardSwitch || atSoftLimit) {
      if (machineState == ST_JOG) {
        abortMotion();
      }
      snprintf(reply, replySize, "NAK,LIMIT");
      return;
    }
    motionHalt();
    // Sans origine, pas de limite logicielle : seuls les fins de course protegent.
    motionBegin(axis, dir, JOG_SPEED, homed, limit);
    strncpy(jogDirection, fields[2], sizeof(jogDirection) - 1);
    jogDirection[sizeof(jogDirection) - 1] = '\0';
    lastJogMs = millis();
    machineState = ST_JOG;
    snprintf(reply, replySize, "ACK");
    return;
  }

  if (strcmp(cmd, "MOVE") == 0) {
    if (count != 4 || !parseDirection(fields[2], &axis, &dir)) {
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
    if (machineState == ST_FAULT) {
      snprintf(reply, replySize, "NAK,FAULT");
      return;
    }
    if (machineState != ST_IDLE) {
      snprintf(reply, replySize, "NAK,BUSY");
      return;
    }
    if (!homed) {
      snprintf(reply, replySize, "NAK,NOHOME");
      return;
    }
    long target = axisPos[axis] + dir * um;
    if (target < 0 || target > AXIS_MAX_UM[axis]) {
      snprintf(reply, replySize, "NAK,LIMIT");
      return;
    }
    motionBegin(axis, dir, MOVE_SPEED, true, target);
    motionSeq = seq;
    machineState = ST_MOVING;
    snprintf(reply, replySize, "ACK");
    return;
  }

  if (strcmp(cmd, "HOME") == 0) {
    if (machineState == ST_FAULT) {
      snprintf(reply, replySize, "NAK,FAULT");
      return;
    }
    if (machineState != ST_IDLE) {
      snprintf(reply, replySize, "NAK,BUSY");
      return;
    }
    homed = false;
    homingStep = 0;
    motionSeq = seq;
    machineState = ST_HOMING;
    startHomingStep();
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
    // Seul le defaut de liaison s'efface seul ; le jog n'est pas relance.
    if (machineState == ST_FAULT && faultCode == FAULT_LINK) {
      machineState = ST_IDLE;
      faultCode = FAULT_NONE;
    }
    digitalWrite(LINK_LED_PIN, LOW);
  }

  // Heartbeat : renvoie l'etat, sans memoire anti-doublon.
  if (strcmp(fields[1], "HB") == 0) {
    char body[48];
    snprintf(body, sizeof(body), "ST,%s,%s,%d,%ld,%ld,%s", stateName(),
             jogDirection[0] ? jogDirection : "-", homed ? 1 : 0,
             axisPos[0], axisPos[1], faultName());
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
  executeCommand(seq, fields, count, reply, sizeof(reply));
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
// Surveillance : arret d'urgence, liaison et homme mort
// ------------------------------------------------------------
void checkTimeouts() {
  unsigned long now = millis();

  if (hwEstop() && !(machineState == ST_FAULT && faultCode == FAULT_ESTOP)) {
    enterFault(FAULT_ESTOP);
  }

  if (machineState == ST_JOG && now - lastJogMs >= JOG_TIMEOUT_MS) {
    abortMotion();
    sendFrame(0, "EV,JOGTIMEOUT");
  }

  if (linkUp && now - lastFrameMs >= LINK_TIMEOUT_MS) {
    linkUp = false;
    digitalWrite(LINK_LED_PIN, HIGH);
    enterFault(FAULT_LINK);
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
  char body[16];
  snprintf(body, sizeof(body), "EV,BOOT,%u", PROTOCOL_VERSION);
  sendFrame(0, body);
}

// ------------------------------------------------------------
// BOUCLE PRINCIPALE
// ------------------------------------------------------------
void loop() {
  readSerial();
  updateMotion();
  checkTimeouts();
}
