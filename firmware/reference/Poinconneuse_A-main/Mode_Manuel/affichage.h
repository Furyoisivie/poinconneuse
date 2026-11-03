#pragma once
#include <Arduino.h>
#include <LiquidCrystal_I2C.h>
#include "config.h"
#include "mouvements.h"   // posX, posY

// =====================================================================
//  AFFICHAGE LCD 20x4
//  Ligne 0 : [ETAT]          Ligne 1 : X: Y:
//  Ligne 2 : line3Buf        Ligne 3 : line4Buf
// =====================================================================

LiquidCrystal_I2C lcd(LCD_ADRESSE, LCD_COLONNES, LCD_LIGNES);

char line3Buf[21] = "Poincon: 2.5mm      ";
char line4Buf[21] = "O X 0.00 Y 0.00     ";

void affichageInit() {
  lcd.init();
  lcd.backlight();
}

void updateLCD(const char* etatMsg) {
  lcd.setCursor(0, 0);
  char buf1[21];
  snprintf(buf1, sizeof(buf1), "[%-18s]", etatMsg);
  lcd.print(buf1);

  lcd.setCursor(0, 1);
  char buf2[21], buf2Y[10], line2[21];
  dtostrf(posX, 5, 1, buf2);
  dtostrf(posY, 5, 1, buf2Y);
  snprintf(line2, sizeof(line2), "X:%s Y:%s mm", buf2, buf2Y);
  lcd.print(line2);

  lcd.setCursor(0, 2);
  lcd.print(line3Buf);

  lcd.setCursor(0, 3);
  lcd.print(line4Buf);
}

void logEvent(const char* msg) {
  snprintf(line4Buf, sizeof(line4Buf), "%-20s", msg);
  updateLCD("EN COURS");
}

// Ligne 2 : etat du poincon
void afficherPoincon(bool poincon25) {
  snprintf(line3Buf, sizeof(line3Buf), "%-20s", poincon25 ? "Poincon: 2.5mm" : "Poincon: 2.0mm");
}

// Reaffiche uniquement la ligne 3 (ligne 4 de l'ecran)
void rafraichirLigne4() {
  lcd.setCursor(0, 3);
  lcd.print(line4Buf);
}
