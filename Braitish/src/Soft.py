import re
import sys
from pathlib import Path
from datetime import datetime
import serial
from time import sleep

# При запуске файла напрямую Python видит src, а storage.py лежит в корне Hakicz.
ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))

from storage import DB, JsonStorage, StorageError, init_db, parse_time

storage = JsonStorage(DB)


def load_database() -> dict:
    return storage.read_db()


def run_reader(port=""):
    init_db()
    port = port or "COM3"
    while True:
        try:
            with serial.Serial(port, 9600, timeout=1, write_timeout=2) as ser:
                print(f"Открыт {port}. Поднесите карту.")
                listen(ser)
        except (serial.SerialException, OSError):
            print(f"Проверьте {port} и закройте монитор порта. Повтор через 3 секунды.")
            sleep(3)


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
    run_reader(sys.argv[1] if len(sys.argv) > 1 else "")
