"""Правила бронирования не зависят от Flask и способа хранения."""
from datetime import date, datetime, time
from uuid import uuid4
from pathlib import Path
import json

from storage import parse_time

TEST_DAY = -1

# Строки файла идут по порядку перемен. Первый элемент имеет номер 1.
BREAKS = json.loads((Path(__file__).parent / "data/breaks.json").read_text(encoding="utf-8-sig"))


class BookingError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def intervals(day):
    for number, (begin, finish) in enumerate(BREAKS, 1):
        yield (number, datetime.combine(day, time.fromisoformat(begin)),
               datetime.combine(day, time.fromisoformat(finish)))

    # Отдельный тестовый интервал доступен и после начала дня.
    yield TEST_DAY, datetime.combine(day, time.min), datetime.combine(day, time(23))


def overlap(item, cabin_id, start, end):
    # Правая граница свободна: 14:00–14:30 и 14:30–15:00 совместимы.
    return (item["cabin_id"] == cabin_id and
            start < parse_time(item["end"]) and end > parse_time(item["start"]))


def find_conflict(bookings, cabin_id, start, end):
    # Сетка и создание брони используют одну проверку пересечения.
    for booking in bookings:
        if overlap(booking, cabin_id, start, end):
            return booking
    return None


def slot_status(booking, uid, number, start, end, now):
    if end <= now:
        return "past"
    if booking:
        # Своя короткая бронь блокирует тестовый день, но не делает его своим.
        if number == TEST_DAY and booking.get("break_no") != TEST_DAY:
            return "busy"
        return "mine" if booking["user_id"] == uid else "busy"
    if number != TEST_DAY and start < now:
        return "past"
    return "free"


def booking_interval(raw_day, break_no, now):
    """Браузер присылает дату и номер, границы определяет сервер."""
    try:
        day = date.fromisoformat(raw_day)
    except (TypeError, ValueError):
        raise BookingError("Укажите дату.") from None

    options = {number: (start, end) for number, start, end in intervals(day)}
    if type(break_no) is not int or break_no not in options:
        raise BookingError("Выберите перемену из расписания.")

    start, end = options[break_no]
    if break_no == TEST_DAY:
        if end <= now:
            raise BookingError("Тестовый интервал завершился.")
    elif start < now:
        raise BookingError("Эта перемена уже началась.")
    return start, end


def require_user(db, uid):
    if not any(user["id"] == uid for user in db["users"]):
        raise BookingError("Выберите пользователя.", 401)


class BookingService:
    def __init__(self, storage, clock=None):
        self.storage = storage
        # В тестах можно подставить фиксированное время без смены системных часов.
        self.clock = clock or datetime.now

    def get_schedule(self, uid, day):
        db = self.storage.read_db()
        require_user(db, uid)
        now = self.clock()
        grid = []
        for cabin in db["cabins"]:
            slots = []
            for number, start, end in intervals(day):
                match = find_conflict(db["bookings"], cabin["id"], start, end)
                status = slot_status(match, uid, number, start, end, now)
                # В общую сетку отправляем только статус, без данных владельца.
                slots.append(dict(break_no=number, start=start.isoformat(), end=end.isoformat(), status=status))
            grid.append(dict(id=cabin["id"], name=cabin["name"], slots=slots))
        return dict(cabins=grid, today=now.date().isoformat())

    def create_booking(self, uid, cabin_id, raw_day, break_no):
        def change(db):
            require_user(db, uid)
            if not any(c["id"] == cabin_id for c in db["cabins"]):
                raise BookingError("Неизвестная кабинка.")
            start, end = booking_interval(raw_day, break_no, self.clock())
            # Сетка в браузере могла устареть, поэтому проверяем пересечение ещё раз.
            if find_conflict(db["bookings"], cabin_id, start, end):
                raise BookingError("Это время уже заняли. Выберите другую перемену.", 409)
            item = dict(break_no=break_no, id=uuid4().hex, user_id=uid, cabin_id=cabin_id,
                        start=start.isoformat(), end=end.isoformat())
            db["bookings"].append(item)
            return item

        return self.storage.update_db(change)

    def mine(self, uid):
        db = self.storage.read_db()
        require_user(db, uid)
        now = self.clock()
        names = {c["id"]: c["name"] for c in db["cabins"]}
        result = []
        for b in db["bookings"]:
            if b["user_id"] == uid and parse_time(b["end"]) > now:
                result.append(dict(break_no=b.get("break_no"), id=b["id"], name=names[b["cabin_id"]],
                                   start=parse_time(b["start"]).isoformat(),
                                   end=parse_time(b["end"]).isoformat()))
        return sorted(result, key=lambda b: parse_time(b["start"]))

    def cancel_booking(self, uid, booking_id):
        def change(db):
            require_user(db, uid)
            item = next((b for b in db["bookings"] if b["id"] == booking_id), None)
            if not item:
                raise BookingError("Бронь уже удалена.", 404)
            if item["user_id"] != uid:
                raise BookingError("Нельзя отменить чужую бронь.", 403)
            if parse_time(item["end"]) <= self.clock():
                raise BookingError("Бронь уже завершилась.")
            db["bookings"].remove(item)

        self.storage.update_db(change)
