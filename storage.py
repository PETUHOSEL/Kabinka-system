import json
import os
import re
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock


class StorageError(Exception):
    """Файл недоступен или его содержимое нарушает схему."""


def parse_time(value):
    # Старые записи со смещением читаем по часам колледжа без пересчёта.
    return datetime.fromisoformat(value).replace(tzinfo=None)


def validate(db):
    # Индексы по ID нужны для проверки уникальности и связей между списками.
    ids = {}
    for table in ("users", "cabins", "bookings"):
        rows = db[table]
        if not isinstance(rows, list):
            raise ValueError(table)
        ids[table] = set()
        for row in rows:
            key = row["id"]
            if not isinstance(key, str) or not key or key in ids[table]:
                raise ValueError("Некорректный ID")
            ids[table].add(key)
            if table != "bookings" and (not isinstance(row["name"], str) or not row["name"].strip()):
                raise ValueError("Нет имени")

    # Четыре байта храним строкой. Преобразование в число потеряет начальные нули.
    cards = set()
    for user in db["users"]:
        card = user["card_hex"]
        if not re.fullmatch(r"[0-9A-F]{2}(?: [0-9A-F]{2}){3}", card) or card in cards:
            raise ValueError("Некорректный или повторный HEX-ключ")
        cards.add(card)

    for item in db["bookings"]:
        if item["user_id"] not in ids["users"] or item["cabin_id"] not in ids["cabins"]:
            raise ValueError("Неизвестный пользователь или кабинка")
        if parse_time(item["start"]) >= parse_time(item["end"]):
            raise ValueError("Некорректный интервал")


class JsonStorage:
    def __init__(self, path):
        self.path = Path(path)
        # Все потоки сервера используют один экземпляр этого класса.
        self.lock = Lock()

    def _load(self):
        try:
            db = json.loads(self.path.read_text(encoding="utf-8-sig"))
            validate(db)
            return db
        except (OSError, ValueError, TypeError, KeyError) as error:
            # При повреждении файла не затираем существующие записи пустой базой.
            raise StorageError from error

    def read_db(self):
        with self.lock:
            return self._load()

    def update_db(self, change):
        # Под блокировкой выполняется и проверка свободного времени, и запись.
        # Если change отклоняет запрос, исключение прервёт работу до сохранения.
        with self.lock:
            db = self._load()
            result = change(db)
            temporary = None
            try:
                validate(db)
                # Копируем ключ из профиля только в файл, не меняя объект ответа API.
                cards = {u["id"]: u["card_hex"] for u in db["users"]}
                db["bookings"] = [
                    {**b, "card_hex": cards[b["user_id"]]} for b in db["bookings"]
                ]
                # Файл должен быть на том же диске. Перед заменой закрываем его для Windows.
                with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                        suffix=".tmp", delete=False) as out:
                    temporary = Path(out.name)
                    json.dump(db, out, ensure_ascii=False, indent=2)
                    out.write("\n")
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(temporary, self.path)
                return result
            except (OSError, ValueError, TypeError, KeyError) as error:
                if temporary:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass  # Не подменяем исходную ошибку ошибкой очистки.
                raise StorageError from error


# У сайта и считывателя один путь независимо от текущей папки запуска.
ROOT = Path(__file__).resolve().parent
DB = ROOT / "testingDatabase.json"


def init_db():
    if DB.exists():
        return
    # При обновлении берём прежнюю базу вместе с бронями.
    old = ROOT / "data/db.json"
    source = old if old.exists() else ROOT / "data/db.example.json"
    JsonStorage(source).read_db()
    content = source.read_bytes()
    try:
        with DB.open("xb") as target:
            target.write(content)
    except FileExistsError:
        pass
