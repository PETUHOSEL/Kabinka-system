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


def normalize_port(value):
    """И аргумент Start.bat, и ответ в консоли могут быть '3' или 'COM3'."""
    port = value.strip().upper()
    if port.isdigit():
        port = "COM" + port
    if port and not re.fullmatch(r"COM[1-9]\d*", port):
        raise ValueError("Неверный номер порта. Пример: COM3.")
    return port


def choose_port(ports):
    candidates = []
    for port in ports:
        is_arduino = port.vid in (0x2341, 0x2A03) or "arduino" in port.description.lower()
        is_ch340 = (port.vid, port.pid) == (0x1A86, 0x7523)
        if is_arduino or is_ch340:
            candidates.append(port.device)

    # Если плат несколько, выбор оставляем пользователю.
    if len(candidates) == 1:
        return candidates[0]
    return None


def ask_port(ports):
    print("Укажите порт Arduino. Доступны:")
    for port in ports:
        print(port.device, port.description)
    try:
        answer = input("COM-порт (например COM3), Enter — искать автоматически: ")
    except EOFError:
        return ""
    return normalize_port(answer)


def run_reader(port=""):
    """Ручной выбор имеет приоритет. После отключения платы пробуем снова."""
    init_db()
    try:
        port = normalize_port(port)
    except ValueError as error:
        print(error, "Включён автоматический поиск.")
        port = ""

    last_prompt = None
    last_message = None
    while True:
        try:
            ports = list(list_ports.comports())
            device = port or choose_port(ports)
            # После Enter не задаём тот же вопрос каждые три секунды.
            names = sorted(p.device for p in ports)
            if not names:
                last_prompt = None
            elif not device and names != last_prompt:
                try:
                    port = ask_port(ports)
                except ValueError as error:
                    print(error)
                    continue
                last_prompt = names
                device = port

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


def parse_uid(data: bytes) -> str | None:
    # При тайм-ауте readline может вернуть только часть строки.
    if not data.endswith(b"\n"):
        return None

    message = data.decode("ascii", errors="replace").strip()
    if not message.startswith("UID:"):
        return None

    key = message.removeprefix("UID:")
    print("Получен ключ:", key)
    if not re.fullmatch(r"[0-9A-F]{2}(?: [0-9A-F]{2}){3}", key):
        print(" Невалидный ключ")
        return None
    return key


def has_active_booking(bookings, key, now):
    """Конец брони не входит в интервал. На стенде один считыватель на все кабинки."""
    for booking in bookings:
        if booking["card_hex"] != key:
            continue
        start = parse_time(booking["start"])
        end = parse_time(booking["end"])
        if start <= now < end:
            return True
    return False


def listen(ser):
    while True:
        key = parse_uid(ser.readline())
        if key is None:
            continue

        print(" Валидный ключ")
        # Читаем заново при каждом сканировании, чтобы учесть отмены с сайта.
        try:
            bookings = load_database()["bookings"]
        except StorageError:
            print("Не удалось прочитать базу бронирований")
            continue

        if has_active_booking(bookings, key, datetime.now()):
            print("  ПРОПУСКАЕМ")
            ser.write(b"OPEN\n")


if __name__ == "__main__":
    run_reader(sys.argv[1] if len(sys.argv) > 1 else "")
