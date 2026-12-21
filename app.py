"""Веб-слой: HTTP, сессия и подключение хранилища."""
import os
import secrets
from datetime import date
from hashlib import sha256

from flask import Flask, jsonify, render_template, request, session

from booking_service import BookingError, BookingService, require_user
from storage import DB, JsonStorage, StorageError, init_db

INSTANCE = sha256(str(DB).encode()).hexdigest()


def create_app(path=DB, clock=None):
    if path == DB:
        init_db()
    app = Flask(__name__)
    # Случайная подпись действует до перезапуска. В сессии хранится только ID.
    app.config.update(SECRET_KEY=os.getenv("BOOKING_SECRET") or secrets.token_hex(32),
                      SESSION_COOKIE_SAMESITE="Strict", MAX_CONTENT_LENGTH=16384)
    storage = JsonStorage(path)
    service = BookingService(storage, clock)

    @app.errorhandler(BookingError)
    def invalid(error):
        return jsonify(error=str(error)), error.status

    @app.errorhandler(StorageError)
    def unavailable(error):
        app.logger.exception("Ошибка локальной базы")
        return jsonify(error="База недоступна. Проверьте файл и обновите страницу."), 503

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise BookingError("Ожидается объект JSON.")
        return data

    def current_user():
        uid = session.get("uid")
        if not uid:
            raise BookingError("Выберите пользователя.", 401)
        # Вкладки одного браузера делят cookie. Защищаем старую вкладку от
        # случайного действия от имени другого выбранного профиля.
        if request.headers.get("X-Profile", uid) != uid:
            raise BookingError("Профиль изменён в другой вкладке. Обновите страницу.", 401)
        return uid

    @app.get("/api/instance")
    def instance():
        return INSTANCE, 200, {"X-Reader": "1" if app.config.get("READER") else "0"}

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/demo/users")
    def users():
        # Выбираем разрешённые поля явно, чтобы card_hex не попал в браузер.
        public = [dict(id=u["id"], name=u["name"]) for u in storage.read_db()["users"]]
        return jsonify(users=public, current=session.get("uid"),
                       today=service.clock().date().isoformat())

    @app.post("/api/demo/session")
    def choose_user():
        uid = body().get("user_id")
        require_user(storage.read_db(), uid)
        session["uid"] = uid
        return "", 204

    @app.get("/api/schedule")
    def schedule():
        uid = current_user()
        try:
            day = date.fromisoformat(request.args.get("date", ""))
        except ValueError:
            raise BookingError("Некорректная дата.") from None
        return jsonify(service.get_schedule(uid, day))

    @app.post("/api/bookings")
    def create():
        data = body()
        # Идентификатор владельца берём из сессии, конец вычисляет сервис.
        return jsonify(service.create_booking(current_user(), data.get("cabin_id"),
                                              data.get("date"), data.get("break_no"))), 201

    @app.get("/api/bookings/mine")
    def mine():
        return jsonify(service.mine(current_user()))

    @app.delete("/api/bookings/<booking_id>")
    def cancel(booking_id):
        service.cancel_booking(current_user(), booking_id)
        return "", 204

    return app


if __name__ == "__main__":
    import sys
    import webbrowser
    from threading import Thread
    from werkzeug.serving import make_server

    reader = "--reader" in sys.argv
    if reader:
        from Braitish.src.Soft import run_reader
        args = sys.argv[sys.argv.index("--reader") + 1:]
        port = args[0].strip().upper() if args else ""

    if "--open" in sys.argv:
        from urllib.request import urlopen
        from urllib.error import HTTPError, URLError

        try:
            with urlopen("http://127.0.0.1:5000/api/instance", timeout=2) as response:
                same = response.read(128).decode() == INSTANCE
                has_reader = response.headers.get("X-Reader") == "1"
        except HTTPError:
            same = False
        except URLError:
            same = None
        if same:
            webbrowser.open("http://127.0.0.1:5000/")
            if reader and not has_reader:
                # Сайт уже запущен отдельно. Обслуживаем только плату.
                run_reader(port)
            sys.exit(0)
        if same is False:
            sys.exit("Порт 5000 занят другой копией. Закройте её и повторите запуск.")

    app = create_app()
    app.config["READER"] = reader
    print("База бронирований:", DB)
    # Сначала занимаем порт HTTP, затем открываем браузер и подключаем плату.
    server = make_server("127.0.0.1", 5000, app, threaded=True)
    print("Сайт: http://127.0.0.1:5000/  |  Для остановки нажмите Ctrl+C")
    if "--open" in sys.argv:
        webbrowser.open("http://127.0.0.1:5000/")
    if reader:
        Thread(target=run_reader, args=(port,), daemon=True).start()
    server.serve_forever()
