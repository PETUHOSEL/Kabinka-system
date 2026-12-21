#include <Arduino.h>

#include <SPI.h>
#include <MFRC522.h>

#define RST_PIN         9         
#define SS_PIN        10  

#define CLOSE_PIN 7   
#define OPEN_PIN 6

struct DOOR 
{
  byte ssPin;
  byte rstPin;
  MFRC522 mfrc522; 

  bool state = false;

  DOOR(int ss, int rst) : ssPin(ss), rstPin(rst), mfrc522(ss, rst) {}
};
DOOR door(SS_PIN, RST_PIN);
MFRC522 mfrc522 = door.mfrc522;

void setup() {
  Serial.begin(9600);

  SPI.begin();

  mfrc522.PCD_Init();

  mfrc522.PCD_DumpVersionToSerial();

  pinMode(CLOSE_PIN, OUTPUT);
  pinMode(OPEN_PIN, OUTPUT);

  digitalWrite(CLOSE_PIN, HIGH);
}
void OpenDoor(unsigned long StartTime)
{ 
  digitalWrite(CLOSE_PIN, LOW);
  digitalWrite(OPEN_PIN, HIGH);


  unsigned long now = millis();
  while (now - StartTime < 2000)
  {
    now = millis();
  }
  door.state = false;

  digitalWrite(CLOSE_PIN, HIGH);
  digitalWrite(OPEN_PIN, LOW);
}

bool CheckRules()
{
  if (!mfrc522.PICC_IsNewCardPresent()) {
    return false;
  }

  if (!mfrc522.PICC_ReadCardSerial()) {
    return false;
  }
  if (door.state) {
    return false;
  }
  return true;
}

void loop() {
  if (!CheckRules()) {
    return;
  }
  // Обозначаем тип передаваемой информации
  Serial.print("UID:");
  // Передаём HEX-ключ
  for (byte i = 0; i < mfrc522.uid.size; i++) {
      // Сохраняем ведущие нули
      if (mfrc522.uid.uidByte[i] < 0x10) {
          Serial.print("0");
      }
      Serial.print(mfrc522.uid.uidByte[i], HEX);
      // Разделяем байты пробелами
      if (i < mfrc522.uid.size - 1) {
          Serial.print(" ");
      }
  }
  // Обозначаем конец сообщения
  Serial.println();
  if (Serial.available() == 0) {
    String command = Serial.readStringUntil('\n');
    if (command == "OPEN"){
      OpenDoor(millis());
    }
    else if (command == "CLOSE") {
      digitalWrite(CLOSE_PIN, LOW);
      delay(200);
      digitalWrite(CLOSE_PIN, HIGH);
    }
  }
  

  mfrc522.PICC_DumpToSerial(&(mfrc522.uid));
}