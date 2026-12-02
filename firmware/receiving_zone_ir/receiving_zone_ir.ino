// NodeMCU 1.0 (ESP-12E Module), ESP8266 core 3.1.2.
// IR: D5 input, active LOW. Servo: D4, unchanged reward cycle.
// Serial: 115200; ZONE UNKNOWN/CLEAR/OCCUPIED + REWARD receipts.
// No distance reports: the existing GUI uses its digital-zone path.
#include <Arduino.h>
#include <Servo.h>
#include <string.h>

// Reflective IR module: D output -> NodeMCU D5 (GPIO14).
// LOW means an object is detected; HIGH means the area is clear.
constexpr uint8_t IR_PIN = D5;
constexpr uint8_t SERVO_PIN = D4;

constexpr uint32_t SAMPLE_INTERVAL_MS = 75;
constexpr uint32_t OCCUPIED_DEBOUNCE_MS = 1500;
constexpr uint32_t CLEAR_DEBOUNCE_MS = 600;
constexpr uint32_t HEARTBEAT_INTERVAL_MS = 500;

constexpr int GATE_CLOSED_DEG = 0;
// New opening endpoint at 2000 us using the ESP8266 Servo defaults.
constexpr int GATE_OPEN_DEG = 180;
constexpr int GATE_STEP_DEG = 3;
constexpr uint32_t GATE_STEP_MS = 30;
constexpr uint32_t GATE_OPEN_MS = 700;
constexpr uint32_t GATE_CLOSE_SETTLE_MS = 150;
constexpr char REWARD_COMMAND[] = "REWARD";
constexpr size_t REWARD_COMMAND_LENGTH = sizeof(REWARD_COMMAND) - 1;
constexpr uint8_t MAX_SERIAL_BYTES_PER_LOOP = 32;

enum class ZoneState : uint8_t { Unknown, Clear, Occupied };

ZoneState zone = ZoneState::Unknown;
ZoneState candidateZone = ZoneState::Unknown;
uint32_t candidateSince = 0;
uint32_t lastSampleAt = 0;
uint32_t lastReportAt = 0;

enum class GateState : uint8_t { Idle, Opening, Holding, Closing, Settling };

Servo gateServo;
GateState gateState = GateState::Idle;
int gateAngle = GATE_CLOSED_DEG;
uint32_t gateChangedAt = 0;
char commandLine[REWARD_COMMAND_LENGTH + 1];  // Allow one trailing CR.
size_t commandLength = 0;
bool discardLine = false;

static void reportZone(uint32_t now) {
  // Diagnostic lines are ignored by the GUI's ZONE/REWARD parser.
  // Keep the line below 96 bytes, including at the millis() rollover.
  Serial.print(F("IR D5="));
  Serial.print(digitalRead(IR_PIN) == LOW ? F("LOW") : F("HIGH"));
  Serial.print(F(" candidate="));
  Serial.print(candidateZone == ZoneState::Unknown ? F("UNKNOWN") :
               candidateZone == ZoneState::Occupied ? F("LOW") : F("HIGH"));
  Serial.print(F(" held_ms="));
  Serial.print(now - candidateSince);
  Serial.print(F(" uptime_ms="));
  Serial.print(now);
  Serial.print('\n');
  switch (zone) {
    case ZoneState::Unknown:
      Serial.print(F("ZONE UNKNOWN\n"));
      break;
    case ZoneState::Clear:
      Serial.print(F("ZONE CLEAR\n"));
      break;
    case ZoneState::Occupied:
      Serial.print(F("ZONE OCCUPIED\n"));
      break;
  }
  lastReportAt = now;
}

static void pollZone(uint32_t now) {
  if (now - lastSampleAt < SAMPLE_INTERVAL_MS) return;
  lastSampleAt = now;

  const ZoneState sampledZone =
      digitalRead(IR_PIN) == LOW ? ZoneState::Occupied : ZoneState::Clear;
  const uint32_t debounceMs = sampledZone == ZoneState::Occupied
      ? OCCUPIED_DEBOUNCE_MS : CLEAR_DEBOUNCE_MS;

  if (sampledZone != candidateZone) {
    candidateZone = sampledZone;
    candidateSince = now;
  }
  if (candidateZone != zone && now - candidateSince >= debounceMs) {
    zone = candidateZone;
    reportZone(now);
  }
}

static void readRewardCommands() {
  for (uint8_t read = 0; read < MAX_SERIAL_BYTES_PER_LOOP && Serial.available() > 0; ++read) {
    const int byte = Serial.read();
    if (byte == '\n') {
      const bool complete = commandLength == REWARD_COMMAND_LENGTH ||
          (commandLength == sizeof(commandLine) && commandLine[REWARD_COMMAND_LENGTH] == '\r');
      const bool isReward = !discardLine && complete &&
          memcmp(commandLine, REWARD_COMMAND, REWARD_COMMAND_LENGTH) == 0;
      commandLength = 0;
      discardLine = false;

      if (isReward && gateState == GateState::Idle) {
        gateState = GateState::Opening;
        gateChangedAt = millis();
        Serial.print(F("Reward started\n"));
      }
    } else if (!discardLine) {
      if (commandLength < sizeof(commandLine)) {
        commandLine[commandLength++] = static_cast<char>(byte);
      } else {
        discardLine = true;
      }
    }
  }
}

static void pollRewardGate(uint32_t now) {
  const uint32_t elapsed = now - gateChangedAt;
  switch (gateState) {
    case GateState::Idle:
      return;
    case GateState::Holding:
      if (elapsed >= GATE_OPEN_MS) {
        gateState = GateState::Closing;
        gateChangedAt = now;
      }
      return;
    case GateState::Settling:
      if (elapsed >= GATE_CLOSE_SETTLE_MS) {
        gateState = GateState::Idle;
        Serial.print(F("Reward closed\n"));
      }
      return;
    case GateState::Opening:
    case GateState::Closing:
      break;
  }
  if (elapsed < GATE_STEP_MS) return;

  // Small position changes limit the abrupt load on the shared USB supply.
  const bool opening = gateState == GateState::Opening;
  const int target = opening ? GATE_OPEN_DEG : GATE_CLOSED_DEG;
  const int remaining = target - gateAngle;
  if (remaining > GATE_STEP_DEG) {
    gateAngle += GATE_STEP_DEG;
  } else if (remaining < -GATE_STEP_DEG) {
    gateAngle -= GATE_STEP_DEG;
  } else {
    gateAngle = target;
  }
  gateServo.write(gateAngle);
  gateChangedAt = now;

  if (gateAngle == target) {
    gateState = opening ? GateState::Holding : GateState::Settling;
    if (opening) Serial.print(F("Reward opened\n"));
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(IR_PIN, INPUT_PULLUP);
  Serial.print(F("FIRMWARE receiving_zone_ir v1.1 D5 LOW_ACTIVE\n"));
  // The ESP8266 Servo library uses the stored position as its initial output.
  gateServo.write(GATE_CLOSED_DEG);
  gateServo.attach(SERVO_PIN);

  lastSampleAt = millis();
  reportZone(lastSampleAt);
}

void loop() {
  readRewardCommands();
  const uint32_t now = millis();
  pollRewardGate(now);

  pollZone(now);
  const uint32_t reportAt = millis();
  if (reportAt - lastReportAt >= HEARTBEAT_INTERVAL_MS) {
    reportZone(reportAt);
  }
}
