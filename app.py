"""PHOENIX: первый игровой фрагмент. Запуск: python app.py."""

import json
import secrets
from pathlib import Path

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for

from content import EVIDENCE, SUSPECTS
from db import close_db, get_db, init_db


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    instance = Path(app.instance_path)
    instance.mkdir(parents=True, exist_ok=True)
    app.config.from_mapping(
        DATABASE=str(instance / "phoenix.sqlite3"),
        MAX_CONTENT_LENGTH=64 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        key_file = instance / "secret.key"
        if not key_file.exists():
            try:
                with key_file.open("x", encoding="utf-8") as file:
                    file.write(secrets.token_hex(32))
            except FileExistsError:
                pass
        app.config["SECRET_KEY"] = key_file.read_text(encoding="utf-8")

    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()

    @app.before_request
    def load_team():
        if request.endpoint == "static":
            return
        # Даже отклонённая форма должна получить полноценную страницу ошибки.
        g.team = {"name": "Моя команда"}
        g.saved = set()
        # Каждый браузер получает собственное рабочее пространство.
        if "team_id" not in session:
            session["team_id"] = secrets.token_urlsafe(24)
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        if request.method == "POST":
            submitted = request.form.get("csrf", "")
            if not secrets.compare_digest(submitted.encode(), session["csrf"].encode()):
                abort(400, "Форма устарела. Обновите страницу и попробуйте ещё раз.")
        db = get_db()
        db.execute("INSERT OR IGNORE INTO teams (id) VALUES (?)", (session["team_id"],))
        db.commit()
        g.team = db.execute("SELECT * FROM teams WHERE id = ?", (session["team_id"],)).fetchone()
        g.saved = {row["evidence_id"] for row in db.execute(
            "SELECT evidence_id FROM bookmarks WHERE team_id = ?", (session["team_id"],)
        )}

    @app.context_processor
    def shared_context():
        return {"suspects": SUSPECTS, "evidence_count": len(EVIDENCE)}

    @app.after_request
    def private_pages(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/")
    def overview():
        return render_template("overview.html", active="overview", title="Обзор дела", evidence=EVIDENCE[:2])

    @app.get("/suspects")
    def suspects():
        return render_template("suspects.html", active="suspects", title="Подозреваемые")

    @app.get("/suspects/<suspect_id>")
    def suspect_detail(suspect_id):
        person = next((p for p in SUSPECTS if p["id"] == suspect_id), None)
        if person is None:
            abort(404)
        related = [item for item in EVIDENCE if suspect_id in item["suspects"]]
        return render_template("suspect.html", active="suspects", title=person["name"], person=person, evidence=related)

    @app.get("/evidence")
    def evidence():
        query = request.args.get("q", "").strip()[:200]
        saved_only = request.args.get("saved") == "1"
        results = [item for item in EVIDENCE if query.casefold() in
                   " ".join([item["title"], item["body"], item["kind"], item["number"]]).casefold()
                   and (not saved_only or item["id"] in g.saved)]
        return render_template("evidence.html", active="evidence", title="Материалы дела", evidence=results, query=query, saved_only=saved_only)

    @app.get("/evidence/<evidence_id>")
    def evidence_detail(evidence_id):
        item = next((e for e in EVIDENCE if e["id"] == evidence_id), None)
        if item is None:
            abort(404)
        return render_template("document.html", active="evidence", title=item["title"], item=item)

    @app.post("/evidence/<evidence_id>/bookmark")
    def bookmark(evidence_id):
        if not any(item["id"] == evidence_id for item in EVIDENCE):
            abort(404)
        db = get_db()
        if evidence_id in g.saved:
            db.execute("DELETE FROM bookmarks WHERE team_id = ? AND evidence_id = ?", (g.team["id"], evidence_id))
            flash("Материал убран из избранного.")
        else:
            db.execute("INSERT INTO bookmarks VALUES (?, ?)", (g.team["id"], evidence_id))
            flash("Материал добавлен в избранное.")
        db.commit()
        return redirect(url_for("evidence_detail", evidence_id=evidence_id))

    @app.route("/notebook", methods=["GET", "POST"])
    def notebook():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            notes = request.form.get("notes", "")
            if not 1 <= len(name) <= 60 or len(notes) > 12000:
                abort(400, "Название: от 1 до 60 символов. Заметки: до 12 000 символов.")
            db = get_db()
            db.execute("UPDATE teams SET name = ?, notes = ? WHERE id = ?", (name, notes, g.team["id"]))
            db.commit()
            flash("Блокнот сохранён.")
            return redirect(url_for("notebook"))
        return render_template("notebook.html", active="notebook", title="Блокнот команды", evidence=[e for e in EVIDENCE if e["id"] in g.saved])

    @app.route("/theory", methods=["GET", "POST"])
    def theory():
        if request.method == "POST":
            suspect_id = request.form.get("suspect", "")
            if suspect_id and suspect_id not in {p["id"] for p in SUSPECTS}:
                abort(400, "Выберите подозреваемого из списка.")
            values = [request.form.get(field, "").strip() for field in ("motive", "method", "proof")]
            if any(len(value) > 4000 for value in values):
                abort(400, "Каждое поле может содержать до 4 000 символов.")
            db = get_db()
            db.execute("UPDATE teams SET suspect = ?, motive = ?, method = ?, proof = ? WHERE id = ?",
                       (suspect_id, *values, g.team["id"]))
            db.commit()
            flash("Предварительная версия сохранена. Её можно изменить.")
            return redirect(url_for("theory"))
        return render_template("theory.html", active="theory", title="Версия команды")

    @app.get("/report")
    def report():
        suspect_name = next((p["name"] for p in SUSPECTS if p["id"] == g.team["suspect"]), "Не выбран")
        data = {"Дело": "PHOENIX / 001", "Команда": g.team["name"], "Подозреваемый": suspect_name,
                "Мотив": g.team["motive"], "Способ": g.team["method"], "Доказательства": g.team["proof"],
                "Заметки": g.team["notes"], "Избранные материалы": [e["number"] for e in EVIDENCE if e["id"] in g.saved]}
        return Response(json.dumps(data, ensure_ascii=False, indent=2), mimetype="application/json",
                        headers={"Content-Disposition": 'attachment; filename="phoenix-report.json"'})

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def error_page(error):
        message = error.description if error.code == 400 else ("Такого материала нет в деле." if error.code == 404 else "Форма слишком большая.")
        return render_template("error.html", active="", title="Не удалось открыть материал", message=message), error.code

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=False)
