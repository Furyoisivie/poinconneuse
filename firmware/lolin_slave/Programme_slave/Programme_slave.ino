
#include <Arduino.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

// ============================================================
// LOLIN D1 MINI / ESP8266
// UART : 9600 bauds
// Fonction : communication avec la Raspberry Pi
// IMPORTANT : aucun moteur n'est commande par ce programme.
// ============================================================

const unsigned long SERIAL_BAUDRATE = 9600;
const size_t MAX_LINE_LENGTH = 120;
const float MAX_MOVE_MM = 1000.0f;

// HEARTBEAT : la Raspberry Pi envoie PING toutes les 500 ms.
// Sans aucune ligne recue pendant ce delai, la liaison est declaree perdue
// et le JOG est coupe (securite si la Pi ou l'interface plante).
const unsigned long LINK_TIMEOUT_MS = 1500;

// Une ligne commencee mais jamais terminee par LF (octets parasites,
// debranchement) est abandonnee apres ce delai pour ne pas polluer la
// commande suivante.
const unsigned long PARTIAL_LINE_TIMEOUT_MS = 200;

// LED integree du D1 mini (GPIO2, active a l'etat bas) :
// allumee = liaison OK, eteinte = liaison perdue / jamais etablie.
const uint8_t LINK_LED_PIN = LED_BUILTIN;

char inputBuffer[MAX_LINE_LENGTH];
size_t inputLength = 0;
bool lineOverflow = false;
unsigned long lastByteMs = 0;

// Etat de la liaison avec la Raspberry Pi
bool linkUp = false;
unsigned long lastLineMs = 0;

// Etat simule du JOG
bool jogActive = false;
char jogDirection[3] = "";

// ------------------------------------------------------------
// Envoi d'un message sur l'UART
// ------------------------------------------------------------
void sendMessage(const char* message) {
  Serial.println(message);
}

// ------------------------------------------------------------
// Verification d'une direction valide
// ------------------------------------------------------------
bool isValidDirection(const char* direction) {
  return strcmp(direction, "X+") == 0 ||
         strcmp(direction, "X-") == 0 ||
         strcmp(direction, "Y+") == 0 ||
         strcmp(direction, "Y-") == 0;
}

// ------------------------------------------------------------
// Traitement de MOVE
// Format : MOVE X+ 10
// La distance est exprimee en millimetres.
// ------------------------------------------------------------
void handleMove(char* arguments) {
  char direction[8] = "";
  char distanceText[24] = "";
  char extra[8] = "";

  int fields = sscanf(
    arguments,
    "%7s %23s %7s",
    direction,
    distanceText,
    extra
  );

  if (fields != 2) {
    sendMessage("ERROR MOVE FORMAT");
    return;
  }

  if (!isValidDirection(direction)) {
    sendMessage("ERROR MOVE DIRECTION");
    return;
  }

  char* endPointer = nullptr;
  float distanceMm = strtof(distanceText, &endPointer);

  if (endPointer == distanceText || *endPointer != '\0') {
    sendMessage("ERROR MOVE DISTANCE");
    return;
  }

  if (!isfinite(distanceMm) ||
      distanceMm <= 0.0f ||
      distanceMm > MAX_MOVE_MM) {
    sendMessage("ERROR MOVE RANGE");
    return;
  }

  // Conversion en micrometres pour l'affichage
  float distanceUm = distanceMm * 1000.0f;

  Serial.print("SIM MOVE ");
  Serial.print(direction);
  Serial.print(" ");
  Serial.print(distanceMm, 6);
  Serial.print(" mm (");
  Serial.print(distanceUm, 3);
  Serial.println(" um)");

  // Aucun moteur n'est commande ici.
}

// ------------------------------------------------------------
// Traitement de JOG
// Formats acceptes :
// JOG X+ FLAG ON
// JOG X+ FLAG OFF
// ------------------------------------------------------------
void handleJog(char* arguments) {
  char direction[8] = "";
  char flag[8] = "";
  char state[8] = "";
  char extra[8] = "";

  int fields = sscanf(
    arguments,
    "%7s %7s %7s %7s",
    direction,
    flag,
    state,
    extra
  );

  if (fields != 3) {
    sendMessage("ERROR JOG FORMAT");
    return;
  }

  if (!isValidDirection(direction) ||
      strcmp(flag, "FLAG") != 0) {
    sendMessage("ERROR JOG ARGUMENT");
    return;
  }

  if (strcmp(state, "ON") == 0) {
    jogActive = true;
    strncpy(jogDirection, direction, sizeof(jogDirection) - 1);
    jogDirection[sizeof(jogDirection) - 1] = '\0';

    Serial.print("SIM JOG ");
    Serial.print(jogDirection);
    Serial.println(" ON");
  }
  else if (strcmp(state, "OFF") == 0) {
    jogActive = false;
    jogDirection[0] = '\0';
    Serial.print("SIM JOG ");
    Serial.print(direction);
    Serial.println(" OFF");
  }
  else {
    sendMessage("ERROR JOG STATE");
  }

  // Aucun moteur n'est commande ici.
}

// ------------------------------------------------------------
// Traitement d'une commande complete
// ------------------------------------------------------------
void processCommand(char* command) {
  // Supprime les espaces en debut de ligne
  while (*command == ' ' || *command == '\t') {
    command++;
  }

  // Supprime les espaces en fin de ligne
  size_t len = strlen(command);
  while (len > 0 &&
         (command[len - 1] == ' ' ||
          command[len - 1] == '\t')) {
    command[--len] = '\0';
  }

  if (len == 0) {
    return;
  }

  // Le protocole est insensible a la casse
  for (size_t i = 0; command[i] != '\0'; i++) {
    if (command[i] >= 'a' && command[i] <= 'z') {
      command[i] -= ('a' - 'A');
    }
  }

  // HEARTBEAT : reponse exacte attendue par la Raspberry Pi
  if (strcmp(command, "PING") == 0) {
    sendMessage("PONG");
    return;
  }

  if (strcmp(command, "HELP") == 0) {
    sendMessage("COMMANDS: PING, MOVE, JOG, HOME, STOP, HELP");
    return;
  }

  if (strncmp(command, "MOVE ", 5) == 0) {
    handleMove(command + 5);
    return;
  }

  if (strncmp(command, "JOG ", 4) == 0) {
    handleJog(command + 4);
    return;
  }

  if (strcmp(command, "HOME") == 0) {
    jogActive = false;
    jogDirection[0] = '\0';
    sendMessage("SIM HOME OK - NO MOTOR");
    return;
  }

  if (strcmp(command, "STOP") == 0) {
    jogActive = false;
    jogDirection[0] = '\0';
    sendMessage("SIM STOP OK - NO MOTOR");
    return;
  }

  sendMessage("ERROR UNKNOWN COMMAND");
}

// ------------------------------------------------------------
// Coupure de securite : arrete tout mouvement en cours
// ------------------------------------------------------------
void emergencyStopMotion() {
  if (jogActive) {
    jogActive = false;
    jogDirection[0] = '\0';
    // Aucun moteur n'est commande ici : a remplacer par l'arret reel.
  }
}

// ------------------------------------------------------------
// HEARTBEAT : toute ligne complete recue prouve que la Pi est vivante
// ------------------------------------------------------------
void markLinkAlive() {
  lastLineMs = millis();
  if (!linkUp) {
    linkUp = true;
    digitalWrite(LINK_LED_PIN, LOW);
  }
}

void checkLinkTimeout() {
  if (linkUp && millis() - lastLineMs >= LINK_TIMEOUT_MS) {
    linkUp = false;
    digitalWrite(LINK_LED_PIN, HIGH);
    bool wasJogging = jogActive;
    emergencyStopMotion();
    // Ligne ignoree par la Pi si elle n'ecoute plus, utile au debogage.
    sendMessage(wasJogging ? "EVENT LINK LOST - JOG STOPPED" : "EVENT LINK LOST");
  }
}

// ------------------------------------------------------------
// Lecture UART : une commande se termine par LF ou CRLF
// ------------------------------------------------------------
void readSerialCommands() {
  // Abandonne une ligne incomplete restee en attente trop longtemps.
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
      markLinkAlive();

      if (lineOverflow) {
        sendMessage("ERROR LINE TOO LONG");
      }
      else {
        inputBuffer[inputLength] = '\0';
        processCommand(inputBuffer);
      }

      inputLength = 0;
      lineOverflow = false;
      continue;
    }

    // Octets parasites (bruit, demarrage de la Pi) : ignores.
    if ((raw < 0x20 || raw > 0x7E) && received != '\t') {
      continue;
    }

    if (!lineOverflow) {
      if (inputLength < MAX_LINE_LENGTH - 1) {
        inputBuffer[inputLength++] = received;
      }
      else {
        lineOverflow = true;
      }
    }
  }
}

// ------------------------------------------------------------
// INITIALISATION
// ------------------------------------------------------------
void setup() {
  pinMode(LINK_LED_PIN, OUTPUT);
  digitalWrite(LINK_LED_PIN, HIGH);

  Serial.begin(SERIAL_BAUDRATE);
  inputLength = 0;
  lineOverflow = false;

  // Au demarrage, le bootloader ESP8266 envoie des octets parasites a
  // 74880 bauds. Un LF seul termine cette ligne "poubelle" cote Pi, pour que
  // le premier PONG arrive sur une ligne propre. Pas d'autre message :
  // le premier PONG doit correspondre a un PING recu.
  Serial.print('\n');
}

// ------------------------------------------------------------
// BOUCLE PRINCIPALE
// ------------------------------------------------------------
void loop() {
  readSerialCommands();
  checkLinkTimeout();
}
