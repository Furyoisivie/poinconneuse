#include "protocol.h"

#include <stdlib.h>
#include <string.h>

#include "config.h"

// CRC-8 (poly 0x07, init 0x00) — crc8("123456789") == 0xF4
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

const char* decodeFrame(char* line, size_t len, uint8_t* seq,
                        char** fields, size_t maxFields, size_t* count) {
  // Format : $payload*HH
  if (len < 5 || line[0] != '$' || line[len - 3] != '*') {
    return "FMT";
  }

  char* payload = line + 1;
  size_t payloadLen = len - 4;
  char* crcText = line + len - 2;
  char* end = nullptr;
  long received = strtol(crcText, &end, 16);
  if (end != crcText + 2 || received != crc8(payload, payloadLen)) {
    return "CRC";
  }
  payload[payloadLen] = '\0';

  // Decoupe en champs separes par des virgules.
  *count = 0;
  char* p = payload;
  while (*count < maxFields) {
    fields[(*count)++] = p;
    char* comma = strchr(p, ',');
    if (comma == nullptr) break;
    *comma = '\0';
    p = comma + 1;
  }
  if (*count < 2) {
    return "FMT";
  }

  long seqValue = strtol(fields[0], &end, 10);
  if (end == fields[0] || *end != '\0' || seqValue < 1 || seqValue > 255) {
    return "FMT";
  }
  *seq = (uint8_t)seqValue;
  return nullptr;
}
