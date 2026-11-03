#pragma once
#include <Arduino.h>
#include "esp_camera.h"
#include "config.h"


// =====================================================================
//  CAMERA OV2640 : configuration, allumage / extinction materielle
// =====================================================================

camera_config_t config;

void cameraInitPins() {
  pinMode(FLASH_GPIO_NUM, OUTPUT);   digitalWrite(FLASH_GPIO_NUM, LOW);
  pinMode(RED_LED_GPIO_NUM, OUTPUT); digitalWrite(RED_LED_GPIO_NUM, LOW);

  // Camera en coupure materielle par defaut
  pinMode(PWDN_GPIO_NUM, OUTPUT);
  digitalWrite(PWDN_GPIO_NUM, HIGH);
}

void preparerConfigCamera() {
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer   = LEDC_TIMER_0;
  config.pin_d0       = Y2_GPIO_NUM;
  config.pin_d1       = Y3_GPIO_NUM;
  config.pin_d2       = Y4_GPIO_NUM;
  config.pin_d3       = Y5_GPIO_NUM;
  config.pin_d4       = Y6_GPIO_NUM;
  config.pin_d5       = Y7_GPIO_NUM;
  config.pin_d6       = Y8_GPIO_NUM;
  config.pin_d7       = Y9_GPIO_NUM;
  config.pin_xclk     = XCLK_GPIO_NUM;
  config.pin_pclk     = PCLK_GPIO_NUM;
  config.pin_vsync    = VSYNC_GPIO_NUM;
  config.pin_href     = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn     = PWDN_GPIO_NUM;
  config.pin_reset    = RESET_GPIO_NUM;
  config.xclk_freq_hz = XCLK_FREQ_HZ;
  config.pixel_format = PIXFORMAT_GRAYSCALE;
  config.frame_size   = FRAMESIZE_VGA;
  config.jpeg_quality = 12;
  config.fb_count     = 2;
}

// Sortie du mode Power Down (l'init du driver se fait T_ALLUMAGE_MS plus tard)
void cameraSortirPowerDown() {
  digitalWrite(PWDN_GPIO_NUM, LOW);
}

// Initialisation du driver et orientation du capteur
bool cameraInitialiser() {
  preparerConfigCamera();

  if (esp_camera_init(&config) != ESP_OK) {
    return false;
  }

  sensor_t * s = esp_camera_sensor_get();
  if (s) {
    s->set_vflip(s, 1);
    s->set_hmirror(s, 0);
  }
  return true;
}

// Exposition et gain automatiques (prechauffage) ou figes (mesure)
void cameraExpositionAuto(bool auto_) {
  sensor_t * s = esp_camera_sensor_get();
  if (s) {
    s->set_exposure_ctrl(s, auto_ ? 1 : 0);
    s->set_gain_ctrl(s, auto_ ? 1 : 0);
  }
}

// Recupere une trame et la rend immediatement (purge)
void cameraPurgerTrame() {
  camera_fb_t *fb = esp_camera_fb_get();
  if (fb) esp_camera_fb_return(fb);
}

// Extinction materielle totale
void cameraArreter() {
  esp_camera_deinit();
  digitalWrite(PWDN_GPIO_NUM, HIGH);   // Power Down : consommation minimale
}
