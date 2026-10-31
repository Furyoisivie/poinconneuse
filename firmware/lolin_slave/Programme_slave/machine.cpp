#include "machine.h"

#include <stdlib.h>
#include <string.h>

#include "config.h"
#include "io.h"
#include "motion.h"
#include "protocol.h"

enum MachineState { ST_IDLE, ST_JOG, ST_MOVING, ST_HOMING, ST_FAULT };
enum FaultCode { FAULT_NONE, FAULT_LINK, FAULT_LIMIT, FAULT_ESTOP, FAULT_HOME };

static MachineState machineState = ST_IDLE;
static FaultCode faultCode = FAULT_NONE;
static bool homed = false;

static char jogDirection[3] = "";
static unsigned long lastJogMs = 0;

static uint8_t motionSeq = 0;     // seq du MOVE/HOME en cours (pour EV,DONE / EV,ABORTED)
static uint8_t homingStep = 0;    // 0 = X cherche, 1 = X recule, 2 = Y cherche, 3 = Y recule

static const char* stateName() {
  switch (machineState) {
    case ST_JOG:    return "JOG";
    case ST_MOVING: return "MOVING";
    case ST_HOMING: return "HOMING";
    case ST_FAULT:  return "FAULT";
    default:        return "IDLE";
  }
}

static const char* faultName() {
  switch (faultCode) {
    case FAULT_LINK:  return "LINK";
    case FAULT_LIMIT: return "LIMIT";
    case FAULT_ESTOP: return "ESTOP";
    case FAULT_HOME:  return "HOME";
    default:          return "-";
  }
}

// "X+" -> axe 0, sens +1. Renvoie false si la direction est invalide.
static bool parseDirection(const char* direction, int* axis, int* dir) {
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
static void abortMotion() {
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

static void enterFault(FaultCode code) {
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
static void startHomingStep() {
  int axis = homingStep / 2;
  if (homingStep % 2 == 0) {
    // Recherche, avec une course maxi : au-dela, le fin de course est
    // considere en panne (sinon l'axe partirait en butee mecanique).
    long maxTravel = AXIS_MAX_UM[axis] + 4 * HOME_PULLOFF_UM;
    motionBegin(axis, -1, HOME_SPEED, true, motionPosition(axis) - maxTravel);
  } else {
    motionBegin(axis, 1, HOME_SPEED, true, 0);
  }
}

// ------------------------------------------------------------
// Evolution des mouvements
// ------------------------------------------------------------
static void updateMotion() {
  MotionEvent ev = motionUpdate();
  if (ev == MOTION_NONE) {
    return;
  }

  if (machineState == ST_HOMING) {
    bool seeking = homingStep % 2 == 0;
    if (ev == MOTION_LIMIT && seeking) {
      // Fin de course mini atteint : cette position vaut -HOME_PULLOFF_UM.
      motionHalt();
      motionSetPosition(homingStep / 2, -HOME_PULLOFF_UM);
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
// Commandes
// ------------------------------------------------------------
static void executeJog(char** fields, size_t count, char* reply, size_t replySize) {
  int axis = 0;
  int dir = 0;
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
  long position = motionPosition(axis);
  long limit = dir > 0 ? AXIS_MAX_UM[axis] : 0;
  bool towardSwitch = dir < 0 ? hwLimitMin(axis) : hwLimitMax(axis);
  bool atSoftLimit = homed && (dir > 0 ? position >= limit : position <= limit);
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
}

static void executeMove(uint8_t seq, char** fields, size_t count, char* reply, size_t replySize) {
  int axis = 0;
  int dir = 0;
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
  long target = motionPosition(axis) + dir * um;
  if (target < 0 || target > AXIS_MAX_UM[axis]) {
    snprintf(reply, replySize, "NAK,LIMIT");
    return;
  }
  motionBegin(axis, dir, MOVE_SPEED, true, target);
  motionSeq = seq;
  machineState = ST_MOVING;
  snprintf(reply, replySize, "ACK");
}

static void executeHome(uint8_t seq, char* reply, size_t replySize) {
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
}

// ------------------------------------------------------------
// API
// ------------------------------------------------------------
void machineExecute(uint8_t seq, char** fields, size_t count, char* reply, size_t replySize) {
  const char* cmd = fields[1];

  if (strcmp(cmd, "STOP") == 0) {
    abortMotion();
    snprintf(reply, replySize, "ACK");
  } else if (strcmp(cmd, "JOGSTOP") == 0) {
    // Relachement d'un bouton de jog : n'interrompt pas un MOVE/HOME.
    if (machineState == ST_JOG) {
      abortMotion();
    }
    snprintf(reply, replySize, "ACK");
  } else if (strcmp(cmd, "VER") == 0) {
    snprintf(reply, replySize, "ACK,%u,%s", PROTOCOL_VERSION, FIRMWARE_NAME);
  } else if (strcmp(cmd, "RESET") == 0) {
    if (machineState == ST_FAULT) {
      if (hwEstop()) {
        snprintf(reply, replySize, "NAK,ESTOP");
        return;
      }
      machineState = ST_IDLE;
      faultCode = FAULT_NONE;
    }
    snprintf(reply, replySize, "ACK");
  } else if (strcmp(cmd, "JOG") == 0) {
    executeJog(fields, count, reply, replySize);
  } else if (strcmp(cmd, "MOVE") == 0) {
    executeMove(seq, fields, count, reply, replySize);
  } else if (strcmp(cmd, "HOME") == 0) {
    executeHome(seq, reply, replySize);
  } else {
    snprintf(reply, replySize, "NAK,UNK");
  }
}

void machineUpdate() {
  updateMotion();

  if (hwEstop() && !(machineState == ST_FAULT && faultCode == FAULT_ESTOP)) {
    enterFault(FAULT_ESTOP);
  }

  if (machineState == ST_JOG && millis() - lastJogMs >= JOG_TIMEOUT_MS) {
    abortMotion();
    sendFrame(0, "EV,JOGTIMEOUT");
  }
}

void machineFormatStatus(char* body, size_t size) {
  snprintf(body, size, "ST,%s,%s,%d,%ld,%ld,%s", stateName(),
           jogDirection[0] ? jogDirection : "-", homed ? 1 : 0,
           motionPosition(0), motionPosition(1), faultName());
}

void machineLinkLost() {
  enterFault(FAULT_LINK);
}

void machineLinkRestored() {
  // Seul le defaut de liaison s'efface seul ; le jog n'est pas relance.
  if (machineState == ST_FAULT && faultCode == FAULT_LINK) {
    machineState = ST_IDLE;
    faultCode = FAULT_NONE;
  }
}
