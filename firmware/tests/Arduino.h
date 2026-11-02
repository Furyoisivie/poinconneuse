#pragma once
// Faux Arduino pour tester le firmware sur PC (horloge virtuelle, mecanique simulee).
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string>
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define LED_BUILTIN 2
extern unsigned long fakeUs;
inline unsigned long micros() { return fakeUs; }
inline unsigned long millis() { return fakeUs / 1000; }
void pinMode(uint8_t pin, uint8_t mode);
void digitalWrite(uint8_t pin, uint8_t v);
int digitalRead(uint8_t pin);
struct FakeSerial {
  std::string out;
  void begin(unsigned long) {}
  void print(const char* s) { out += s; }
  void print(char c) { out += c; }
  int available() { return 0; }
  int read() { return -1; }
};
extern FakeSerial Serial;
