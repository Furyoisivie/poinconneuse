// Tests du firmware du slave sur PC, sans carte (voir run_tests.sh) :
// faux Arduino (Arduino.h de ce dossier, horloge virtuelle) et, pour le
// pilotage reel, mecanique simulee au niveau des broches STEP/DIR/EN et des
// fins de course du CNC Shield V3.
#include <cstring>
#include <cstdlib>
#include <cassert>
#include "config.h"
#include "machine.h"
#include "motion.h"
#include "io.h"

unsigned long fakeUs = 0;
FakeSerial Serial;
volatile uint8_t TCCR1A, TCCR1B, TIMSK1, TIFR1;
volatile uint16_t TCNT1, OCR1A;

// Avance l'horloge de `us` microsecondes ; Timer1 (CTC, 0,5 us par tick)
// declenche l'interruption a l'instant exact de chaque comparaison.
static void advance(unsigned long us) {
  unsigned long target = fakeUs + us;
#if !SLAVE_SIMULATION
  auto timerOn = [] { return (TIMSK1 & _BV(OCIE1A)) && TCCR1B; };
  while (timerOn()) {
    unsigned long toMatch = (OCR1A - TCNT1 + 1) / 2;
    if (fakeUs + toMatch > target) break;
    fakeUs += toMatch;
    TCNT1 = 0;
    TIMER1_COMPA_vect();
  }
  if (timerOn()) TCNT1 += (target - fakeUs) * 2;
#endif
  fakeUs = target;
}

#if !SLAVE_SIMULATION
// Mecanique : position physique en pas, capteur mini actionne a <= 0 pas,
// relache au-dela de 4 pas (hysteresis).
long phys[AXIS_COUNT] = {30000L * 800 / 1000, 20000L * 800 / 1000};
bool pressed[AXIS_COUNT] = {false, false};
bool sensorBroken = false;
int dirLevel[AXIS_COUNT];
bool enabled = false;
long minPhys[AXIS_COUNT];
unsigned long lastRise = 0, minInterval = 0xFFFFFFFF, maxInterval = 0, firstInterval = 0;
long risesInMove = 0;
void pinMode(uint8_t, uint8_t) {}
void digitalWrite(uint8_t pin, uint8_t v) {
  if (pin == STEPPER_EN_PIN) enabled = (v == LOW);
  for (int a = 0; a < AXIS_COUNT; a++) {
    if (pin == DIR_PIN[a]) dirLevel[a] = v;
    if (pin == STEP_PIN[a] && v == HIGH && enabled) {
      phys[a] += dirLevel[a] == HIGH ? 1 : -1;
      if (phys[a] < minPhys[a]) minPhys[a] = phys[a];
      if (risesInMove > 0) {
        unsigned long dt = fakeUs - lastRise;
        if (risesInMove == 1) firstInterval = dt;
        if (dt < minInterval) minInterval = dt;
        if (dt > maxInterval) maxInterval = dt;
      }
      lastRise = fakeUs;
      risesInMove++;
    }
  }
}
int digitalRead(uint8_t pin) {
  for (int a = 0; a < AXIS_COUNT; a++) {
    if (pin == LIMIT_MIN_PIN[a]) {
      if (phys[a] <= 0) pressed[a] = true;
      else if (phys[a] > 4) pressed[a] = false;
      return (pressed[a] && !sensorBroken) ? LOW : HIGH;
    }
  }
  return HIGH;
}
#else
void pinMode(uint8_t, uint8_t) {}
void digitalWrite(uint8_t, uint8_t) {}
int digitalRead(uint8_t) { return HIGH; }
#endif

static std::string cmd(uint8_t seq, const char* text) {
  char buf[64]; strcpy(buf, text);
  char* fields[6]; size_t n = 0; char seqs[4]; snprintf(seqs, 4, "%u", seq);
  fields[n++] = seqs;
  for (char* p = strtok(buf, ","); p; p = strtok(nullptr, ",")) fields[n++] = p;
  char reply[24]; machineExecute(seq, fields, n, reply, sizeof(reply));
  return reply;
}

// Fait tourner la boucle jusqu'a voir `needle` dans la sortie serie.
static bool runUntil(const char* needle, double maxSeconds) {
  unsigned long end = fakeUs + (unsigned long)(maxSeconds * 1e6);
  while (fakeUs < end) {
    advance(10);
    ioUpdate();
    machineUpdate();
    if (Serial.out.find(needle) != std::string::npos) return true;
  }
  return false;
}

static void status() {
  char body[64]; machineFormatStatus(body, sizeof(body));
  printf("  %s\n", body);
}

int main() {
  ioInit(); motionInit();
  int fails = 0;
#define CHECK(c) do { if (c) printf("  ok   %s\n", #c); else { printf("  FAIL %s\n", #c); fails++; } } while (0)

  printf("HOME\n");
  CHECK(cmd(1, "MOVE,X+,1000") == "NAK,NOHOME");
  CHECK(cmd(2, "HOME") == "ACK");
  CHECK(runUntil("EV,DONE,2", 200));
  printf("  %s", Serial.out.c_str()); Serial.out.clear();
  status();
  CHECK(motionPositionUm(0) == HOME_END_UM[0]);
  CHECK(motionPositionUm(1) == HOME_END_UM[1]);
#if !SLAVE_SIMULATION
  printf("  phys X=%ld pas, Y=%ld pas\n", phys[0], phys[1]);
  CHECK(labs(phys[0] - (5 + 4000)) <= 2);           // relachement a ~5 pas, puis +5 mm
  CHECK(labs(phys[1] - (5 + 8000)) <= 2);           // relachement, puis +10 mm (offset Y)

  // Un MOVE doit toujours parcourir exactement umToSteps(delta) pas, meme si la
  // position courante n'est pas un multiple de 1,25 um (ce qui etait le cas
  // pendant l'autocalibration camera : la double conversion pas->um->pas
  // perdait 1 pas par iteration et donnait un decalage erratique).
  printf("MOVE Y+ 2 um repete (precision deterministe)\n");
  long yBefore = phys[1];
  CHECK(cmd(50, "MOVE,Y+,2") == "ACK");             // +1 pas (position Y = 1 pas)
  CHECK(runUntil("EV,DONE,50", 2)); Serial.out.clear();
  CHECK(cmd(51, "MOVE,Y+,2") == "ACK");             // +1 pas (position Y = 2 pas)
  CHECK(runUntil("EV,DONE,51", 2)); Serial.out.clear();
  CHECK(cmd(52, "MOVE,Y+,2") == "ACK");             // +1 pas (position Y = 3 pas)
  CHECK(runUntil("EV,DONE,52", 2)); Serial.out.clear();
  CHECK(phys[1] - yBefore == 3);                    // 3 petits MOVE = 3 pas exacts
  // MOVE Y+ 15 um = umToSteps(15) = 12 pas, quelle que soit la position courante.
  // Avant le fix la position Y = 3 pas donnait 11 pas (14 pas target - 3 pas).
  CHECK(cmd(53, "MOVE,Y+,15") == "ACK");
  CHECK(runUntil("EV,DONE,53", 5)); Serial.out.clear();
  CHECK(phys[1] - yBefore == 15);                   // 3 + 12 = 15 pas exacts
  // Retour en Y = 0 pour la suite (avec rattrapage de jeu Y = 500 um = 400 pas).
  minPhys[1] = phys[1];
  CHECK(cmd(54, "MOVE,Y-,19") == "ACK");            // -15 pas (+ overshoot 400 pas puis retour)
  CHECK(runUntil("EV,DONE,54", 5)); Serial.out.clear();
  CHECK(phys[1] == yBefore);
  CHECK(yBefore - minPhys[1] == umToSteps(BACKLASH_UM[1]));
  CHECK(motionPositionUm(1) == 0);

  printf("MOVE X- 1000 um (rattrapage de jeu)\n");
  long before = phys[0]; minPhys[0] = phys[0]; risesInMove = 0; minInterval = 0xFFFFFFFF;
  CHECK(cmd(3, "MOVE,X-,1000") == "ACK");
  CHECK(runUntil("EV,DONE,3", 10));
  Serial.out.clear();
  CHECK(motionPositionUm(0) == 4000);
  CHECK(phys[0] == before - 800);
  printf("  depassement mini : %ld pas sous la cible\n", (before - 800) - minPhys[0]);
  CHECK((before - 800) - minPhys[0] == 800);

  printf("MOVE X+ 20 mm (rampe)\n");
  risesInMove = 0; minInterval = 0xFFFFFFFF;
  CHECK(cmd(4, "MOVE,X+,20000") == "ACK");
  CHECK(runUntil("EV,DONE,4", 20));
  Serial.out.clear();
  printf("  1er intervalle %lu us, mini %lu us\n", firstInterval, minInterval);
  CHECK(firstInterval >= 1200);   // ~1250 us = 800 pas/s
  CHECK(minInterval >= 490);      // ~500 us = 2000 pas/s maxi
  CHECK(motionPositionUm(0) == 24000);

  printf("Boucle bloquee 1,5 ms toutes les 100 ms (trames UART) : pas reguliers\n");
  risesInMove = 0; minInterval = 0xFFFFFFFF; maxInterval = 0;
  CHECK(cmd(16, "MOVE,X+,20000") == "ACK");
  bool done16 = false;
  for (unsigned long t = 0; t < 20000000UL && !done16; t += 10) {
    advance(t % 100000 == 0 ? 1500 : 10);  // boucle principale figee
    ioUpdate();
    machineUpdate();
    done16 = Serial.out.find("EV,DONE,16") != std::string::npos;
  }
  CHECK(done16);
  Serial.out.clear();
  printf("  intervalle mini %lu us, maxi %lu us\n", minInterval, maxInterval);
  CHECK(minInterval >= 490);
  CHECK(maxInterval <= 1260);     // jamais plus lent que le demarrage (1250 us)
  CHECK(cmd(17, "MOVE,X-,20000") == "ACK");
  CHECK(runUntil("EV,DONE,17", 20));
  Serial.out.clear();
  CHECK(motionPositionUm(0) == 24000);

  printf("Limites\n");
  CHECK(cmd(5, "MOVE,X+,200000") == "NAK,LIMIT");
  CHECK(cmd(6, "MOVE,Y-,14000") == "NAK,LIMIT");  // sous AXIS_MIN_UM (-11 mm)

  printf("Y negatif (1re ligne de la grille a -8,75 mm)\n");
  CHECK(cmd(10, "MOVE,Y-,8750") == "ACK");
  CHECK(runUntil("EV,DONE,10", 10));
  Serial.out.clear();
  CHECK(motionPositionUm(1) == -8750);
  CHECK(cmd(11, "MOVE,Y+,8750") == "ACK");
  CHECK(runUntil("EV,DONE,11", 10));
  Serial.out.clear();

  printf("UNHOME (arret / redemarrage de la Pi)\n");
  // Maintien de couple actif au repos apres MOVE (evite tout glissement au
  // poinconnage) ; UNHOME coupe les drivers et efface l'origine.
  CHECK(enabled);
  CHECK(cmd(12, "UNHOME") == "ACK");
  CHECK(!enabled);
  status();
  CHECK(cmd(13, "MOVE,X+,1000") == "NAK,NOHOME");
  CHECK(cmd(14, "HOME") == "ACK");
  CHECK(runUntil("EV,DONE,14", 200));
  CHECK(cmd(15, "MOVE,X+,19000") == "ACK");  // retour a X = 24 mm pour la suite
  CHECK(runUntil("EV,DONE,15", 20));
  Serial.out.clear();

  printf("Fin de course touche en MOVING -> FAULT LIMIT, drivers coupes\n");
  // On decale le capteur sous l'axe : il s'actionne pendant le mouvement.
  phys[0] = 100;
  CHECK(cmd(7, "MOVE,X-,10000") == "ACK");
  CHECK(runUntil("EV,FAULT,LIMIT", 10));
  CHECK(Serial.out.find("EV,ABORTED,7") != std::string::npos);
  CHECK(!enabled);
  Serial.out.clear(); status();
  CHECK(cmd(8, "RESET") == "ACK");

  printf("Capteur en panne -> FAULT HOME\n");
  sensorBroken = true;
  CHECK(cmd(9, "HOME") == "ACK");
  CHECK(runUntil("EV,FAULT,HOME", 200));
  Serial.out.clear(); status();
#endif
  printf(fails ? "\n%d ECHEC(S)\n" : "\nTOUT OK\n", fails);
  return fails != 0;
}
