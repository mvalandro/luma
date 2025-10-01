#include <Wire.h>
#include <VL53L1X.h>

VL53L1X sensor;

void setup() {
  Serial.begin(9600);
  Wire.begin();

  sensor.setTimeout(500);

  if (!sensor.init()) {
    Serial.println("Errore: Sensore VL53L1X non trovato");
    while (1);
  }

  sensor.setDistanceMode(VL53L1X::Short); // Per distanze ravvicinate
  sensor.setMeasurementTimingBudget(50000); // 50ms

  sensor.startContinuous(50); // misurazioni ogni 50ms
}

void loop() {
  int distanza_mm = sensor.read();

  if (sensor.timeoutOccurred()) {
    Serial.println("Timeout nella lettura");
  } else {
    float distanza_cm = distanza_mm / 10.0;
    Serial.print("Distanza: ");
    Serial.print(distanza_cm, 1); // 1 cifra decimale
    Serial.println(" cm");
  }

  delay(100);
}