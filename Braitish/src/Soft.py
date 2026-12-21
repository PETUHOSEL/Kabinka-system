import re
import sys
from pathlib import Path
from datetime import datetime
import serial
from serial.tools import list_ports
from time import sleep

# При запуске файла напрямую Python видит src, а storage.py лежит в корне Hakicz.
ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))

from storage import DB, JsonStorage, StorageError, init_db, parse_time

storage = JsonStorage(DB)


def load_database() -> dict:
    return storage.read_db()


def choose_port(ports):
    # У стенда USB-конвертер CH340. Встроенный COM1 автоматически не открываем.
    candidates = [p.device for p in ports if p.vid in (0x2341, 0x2A03)
                  or "arduino" in p.description.lower()
                  or (p.vid, p.pid) == (0x1A86, 0x7523)]
    return candidates[0] if len(candidates) == 1 else None


def run_reader(port=""):
    """Запуск отдельно или из Start.bat. Отсутствие платы не останавливает сайт."""
    init_db()
    port = port.strip().upper()
    if port.isdigit():
        port = "COM" + port
    if port and not re.fullmatch(r"COM[1-9]\d*", port):
        print("Ожидался номер порта вида COM3. Включён автоматический поиск.")
        port = ""
    prompted = None
    last_message = None
    while True:
        try:
            ports = list(list_ports.comports())
            device = port or choose_port(ports)
            names = tuple(sorted(p.device for p in ports))
            if not device and names and names != prompted:
                print("Укажите порт Arduino. Доступны:")
                for p in ports:
                    print(p.device, p.description)
                try:
                    device = input("COM-порт (например COM3), Enter — искать автоматически: ").strip().upper()
                except EOFError:
                    device = ""
                if device.isdigit():
                    device = "COM" + device
                if device and not re.fullmatch(r"COM[1-9]\d*", device):
                    print("Неверный номер порта.")
                    continue
                port = device
                prompted = names
            if not names:
                prompted = None
            if device:
                with serial.Serial(device, 9600, timeout=1, write_timeout=2) as ser:
                    print(f"Открыт {device}, 9600 бод. Поднесите карту.")
                    last_message = None
                    listen(ser)
            message = "Ожидаю подключения Arduino по USB…"
        except (serial.SerialException, OSError) as exc:
            message = f"Нет связи с Arduino. Проверьте USB и закройте монитор порта. {exc}"
        if last_message != message:
            print(message)
            last_message = message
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
