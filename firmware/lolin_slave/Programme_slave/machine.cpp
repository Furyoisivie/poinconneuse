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

// Prise d'origine : phases de chaque axe, separees par une pause.
enum HomingPhase { HOME_FAST_SEEK, HOME_BACKOFF, HOME_SLOW_SEEK, HOME_RELEASE, HOME_TO_END };
static int homingAxis = 0;
static HomingPhase homingPhase = HOME_FAST_SEEK;
static bool homingPaused = false;
static unsigned long homingPauseStartMs = 0;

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
    // la position n'est plus fiable, les drivers sont coupes.
    homed = false;
    motionDisable();
    char body[24];
    snprintf(body, sizeof(body), "EV,FAULT,%s", faultName());
    sendFrame(0, body);
  }
}

// ------------------------------------------------------------
// Prise d'origine : X puis Y. Pour chaque axe (code de reference) :
//   approche rapide du fin de course mini -> recul HOME_BACKOFF_UM
//   -> approche lente -> degagement lent jusqu'au relachement du capteur
//   (position -HOME_OFFSET_UM) -> deplacement vers HOME_END_UM.
// Chaque recherche a une course maxi : au-dela, le capteur est considere en
// panne (FAULT HOME) au lieu de laisser l'axe partir en butee.
// ------------------------------------------------------------
static void startHomingPhase() {
  int axis = homingAxis;
  long position = motionPositionSteps(axis);
  switch (homingPhase) {
    case HOME_FAST_SEEK:
      motionBegin(axis, -1, HOME_FAST_SPEED, true,
                  position - umToSteps(AXIS_MAX_UM[axis] + HOME_OFFSET_UM[axis] + HOME_SLOW_MAX_UM));
      break;
    case HOME_BACKOFF:
      motionBegin(axis, 1, HOME_BACKOFF_SPEED, true, position + umToSteps(HOME_BACKOFF_UM));
      break;
    case HOME_SLOW_SEEK:
      motionBegin(axis, -1, HOME_SLOW_SPEED, true, position - umToSteps(HOME_SLOW_MAX_UM));
      break;
    case HOME_RELEASE:
      motionBegin(axis, 1, HOME_RELEASE_SPEED, true, position + umToSteps(HOME_RELEASE_MAX_UM));
      break;
    case HOME_TO_END:
      motionBegin(axis, 1, MOVE_SPEED, true, umToSteps(HOME_END_UM[axis]));
      break;
  }
}

// Phase suivante, apres une pause de HOME_PAUSE_MS.
static void nextHomingPhase(HomingPhase phase) {
  homingPhase = phase;
  homingPaused = true;
  homingPauseStartMs = millis();
}

static void updateHoming(MotionEvent ev) {
  if (homingPaused) {
    if (millis() - homingPauseStartMs >= HOME_PAUSE_MS) {
      homingPaused = false;
      startHomingPhase();
    }
    return;
  }

  // Degagement : le capteur relache donne la reference de l'axe.
  if (homingPhase == HOME_RELEASE && ev == MOTION_NONE && !hwLimitMin(homingAxis)) {
    motionHalt();
    motionSetPositionSteps(homingAxis, -umToSteps(HOME_OFFSET_UM[homingAxis]));
    nextHomingPhase(HOME_TO_END);
    return;
  }
  if (ev == MOTION_NONE) {
    return;
  }

  bool seeking = homingPhase == HOME_FAST_SEEK || homingPhase == HOME_SLOW_SEEK;
  if (seeking && ev == MOTION_LIMIT) {
    nextHomingPhase(homingPhase == HOME_FAST_SEEK ? HOME_BACKOFF : HOME_RELEASE);
  } else if (homingPhase == HOME_BACKOFF && ev == MOTION_REACHED) {
    nextHomingPhase(HOME_SLOW_SEEK);
  } else if (homingPhase == HOME_TO_END && ev == MOTION_REACHED) {
    homingAxis++;
    if (homingAxis < AXIS_COUNT) {
      nextHomingPhase(HOME_FAST_SEEK);
      return;
    }
    homed = true;
    machineState = ST_IDLE;
    sendEvent("DONE", motionSeq);
  } else {
    // Capteur introuvable, jamais relache, ou fin de course inattendu.
    enterFault(FAULT_HOME);
  }
}

// ------------------------------------------------------------
// Evolution des mouvements
// ------------------------------------------------------------
static void updateMotion() {
  MotionEvent ev = motionUpdate();
  if (machineState == ST_HOMING) {
    updateHoming(ev);
    return;
  }
  if (ev == MOTION_NONE) {
    return;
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
  long positionSteps = motionPositionSteps(axis);
  long limitSteps = umToSteps(dir > 0 ? AXIS_MAX_UM[axis] : AXIS_MIN_UM[axis]);
  bool towardSwitch = dir < 0 ? hwLimitMin(axis) : hwLimitMax(axis);
  bool atSoftLimit = homed && (dir > 0 ? positionSteps >= limitSteps : positionSteps <= limitSteps);
  if (towardSwitch || atSoftLimit) {
    if (machineState == ST_JOG) {
      abortMotion();
    }
    snprintf(reply, replySize, "NAK,LIMIT");
    return;
  }
  motionHalt();
  // Sans origine, pas de limite logicielle : seuls les fins de course protegent.
  motionBegin(axis, dir, JOG_SPEED, homed, limitSteps);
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
  // Deplacement en PAS : un seul arrondi (sur le delta reclame), aucune
  // double conversion par rapport a la position courante -> la calibration
  // camera n'accumule plus 1 pas d'ecart par iteration.
  long deltaSteps = umToSteps(um);
  long targetSteps = motionPositionSteps(axis) + dir * deltaSteps;
  if (targetSteps < umToSteps(AXIS_MIN_UM[axis]) || targetSteps > umToSteps(AXIS_MAX_UM[axis])) {
    snprintf(reply, replySize, "NAK,LIMIT");
    return;
  }
  motionBegin(axis, dir, MOVE_SPEED, true, targetSteps, true);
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
  homingAxis = 0;
  homingPhase = HOME_FAST_SEEK;
  homingPaused = false;
  motionSeq = seq;
  machineState = ST_HOMING;
  startHomingPhase();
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
  } else if (strcmp(cmd, "UNHOME") == 0) {
    // Arret ou redemarrage de la Pi : l'origine ne doit pas survivre a
    // l'interface (axes deplacables a la main une fois les drivers coupes).
    abortMotion();
    homed = false;
    motionDisable();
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
           motionPositionUm(0), motionPositionUm(1), faultName());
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
