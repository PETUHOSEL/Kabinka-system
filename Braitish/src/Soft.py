import re
import sys
from pathlib import Path
from datetime import datetime
import serial

# При запуске файла напрямую Python видит src, а storage.py лежит в корне Hakicz.
ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))

from storage import DB, JsonStorage, StorageError, init_db, parse_time

storage = JsonStorage(DB)


def load_database() -> dict:
    return storage.read_db()


def listen(ser):
    while True:
        data = ser.readline()

        # Пропускаем незавершённые сообщения
        if not data.endswith(b"\n"):
            continue

        message = data.decode("ascii", errors="replace").strip()

        # Проверяем тип сообщения
        if message.startswith("UID:"):

            # Убираем префикс
            key = message.removeprefix("UID:")
            print("Получен ключ:", key)
            # Проверяем формат четырёхбайтового ключа
            
            if re.fullmatch(r"[0-9A-F]{2}(?: [0-9A-F]{2}){3}", key):
                print(" Валидный ключ")
                # Результат каждого сканирования учитывает новые брони и отмены.
                try:
                    bookings = load_database()["bookings"]
                except StorageError:
                    print("Не удалось прочитать базу бронирований")
                    continue
                now = datetime.now()
                for booking in bookings:
                    if (booking["card_hex"] == key) and (parse_time(booking["start"]) <= now < parse_time(booking["end"])):
                        print("  ПРОПУСКАЕМ")
                        ser.write(b"OPEN\n")
                        break
            else: 
                print(" Невалидный ключ")
                
if __name__ == "__main__":
    # Импорт модуля для тестов не должен занимать COM3.
    init_db()
    with serial.Serial("COM3", 9600, timeout=1) as ser:
        listen(ser)
