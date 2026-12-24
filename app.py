"""Local Cricket Tournament Management & Live Scoring - Flask application.

Run:   python app.py
Admin: http://localhost:5000/admin/login   (password: env ADMIN_PASSWORD, default "admin123")
"""
import json
import os
import secrets
import threading
import time
import uuid
from datetime import datetime
from functools import wraps

from flask import (Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import models as M

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_ROOT = os.path.join(BASE_DIR, "static", "uploads")
ALLOWED_EXT = {"png", "jpg", "jpeg", "webp"}
DEFAULT_PASSWORD = "admin123"


def _load_secret_key():
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    path = os.path.join(BASE_DIR, ".secret_key")
    # Several gunicorn workers may start at once: create the file atomically so they all end up
    # with the same key (O_EXCL makes exactly one of them the writer).
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    for _ in range(50):
        with open(path) as fh:
            key = fh.read().strip()
        if key:
            return key
        time.sleep(0.1)
    raise RuntimeError("Could not read .secret_key - set the SECRET_KEY environment variable instead.")


app = Flask(__name__)
app.config.update(
    SECRET_KEY=_load_secret_key(),
    MAX_CONTENT_LENGTH=4 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",  # set to 1 when served over HTTPS
    TEMPLATES_AUTO_RELOAD=os.environ.get("FLASK_DEBUG") == "1",
)
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", DEFAULT_PASSWORD)
ADMIN_HASH = generate_password_hash(ADMIN_PASSWORD)

for sub in ("teams", "players", "tournament"):
    os.makedirs(os.path.join(UPLOAD_ROOT, sub), exist_ok=True)


# ----------------------------------------------------------------------------
# database / request plumbing
# ----------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = M.connect()
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# Tiny in-process TTL cache so hundreds of viewers polling every 5 s cost ~1 DB read per 2 s.
_cache = {}
_cache_lock = threading.Lock()
CACHE_TTL = float(os.environ.get("LIVE_CACHE_SECONDS", "2"))


def cached(key, builder, ttl=None):
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    value = builder()
    with _cache_lock:
        if len(_cache) > 500:
            _cache.clear()
        _cache[key] = (now + (CACHE_TTL if ttl is None else ttl), value)
    return value


@app.after_request
def invalidate_cache_on_write(resp):
    # any admin write makes cached live data stale for this worker immediately
    # (other workers refresh within CACHE_TTL seconds)
    if request.method == "POST":
        with _cache_lock:
            _cache.clear()
    return resp


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            if request.path.startswith("/admin/scorer/") or request.is_json:
                return jsonify(error="Session expired. Reload the page and try again."), 400
            flash("Your session expired. Please try again.", "error")
            return redirect(request.referrer or url_for("index"))


def admin_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not session.get("admin"):
            if request.path.startswith("/admin/scorer/") and request.method == "POST":
                return jsonify(error="Please log in again."), 401
            return redirect(url_for("admin_login", next=request.path))
        return fn(*a, **kw)
    return wrapper


def scorer_api(fn):
    """Wrap scorer endpoints: JSON in / JSON out, ScoringError -> 400."""
    @wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except M.ScoringError as exc:
            get_db().rollback()
            return jsonify(error=str(exc)), 400
        except Exception as exc:  # pragma: no cover - defensive
            get_db().rollback()
            app.logger.exception("scorer error")
            return jsonify(error=f"Unexpected error: {exc}"), 500
    return wrapper


# ----------------------------------------------------------------------------
# images
# ----------------------------------------------------------------------------
def _sniff_ok(head, ext):
    if ext == "png":
        return head.startswith(b"\x89PNG")
    if ext in ("jpg", "jpeg"):
        return head.startswith(b"\xff\xd8")
    if ext == "webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return False


def save_image(file_storage, folder):
    """Validate & store an uploaded image. Returns relative path or None if nothing uploaded."""
    if not file_storage or not file_storage.filename:
        return None
    clean = secure_filename(file_storage.filename)
    ext = clean.rsplit(".", 1)[-1].lower() if "." in clean else ""
    if ext not in ALLOWED_EXT:
        raise ValueError("Images must be png, jpg, jpeg or webp.")
    head = file_storage.stream.read(16)
    file_storage.stream.seek(0)
    if not _sniff_ok(head, ext):
        raise ValueError("That file does not look like a valid image.")
    name = f"{uuid.uuid4().hex[:12]}_{clean}"
    file_storage.save(os.path.join(UPLOAD_ROOT, folder, name))
    return f"uploads/{folder}/{name}"


def delete_image(rel):
    if rel and rel.startswith("uploads/"):
        path = os.path.join(BASE_DIR, "static", rel)
        try:
            os.remove(path)
        except OSError:
            pass


DEFAULTS = {"team": "img/default-team.svg", "player": "img/default-player.svg",
            "tournament": "img/default-tournament.svg"}


@app.template_global()
def img(path, kind="team"):
    return url_for("static", filename=path if path else DEFAULTS[kind])


@app.template_filter("dt")
def fmt_dt(value, style="long"):
    try:
        d = datetime.strptime(value, "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return value or ""
    return d.strftime("%d %b, %I:%M %p") if style == "long" else d.strftime("%d %b")


@app.template_filter("dtinput")
def fmt_dt_input(value):
    return (value or "").replace(" ", "T")


@app.template_filter("nrr")
def fmt_nrr(v):
    return f"{(v or 0):+.3f}"


@app.template_filter("overs")
def fmt_overs_filter(balls):
    return M.fmt_overs(balls)


@app.context_processor
def inject_globals():
    settings = get_db().execute("SELECT * FROM tournament_settings WHERE id=1").fetchone()
    return {"settings": settings, "csrf_token": csrf_token, "is_admin": bool(session.get("admin"))}


# ----------------------------------------------------------------------------
# public pages
# ----------------------------------------------------------------------------
@app.route("/")
def index():
    db = get_db()
    live = [M.live_payload(db, m["id"]) for m in M.list_matches(db, "Live")]
    upcoming = M.list_matches(db, "Upcoming", "ASC", 6)
    recent = M.list_matches(db, "Completed", "DESC", 6)
    recent_scores = {m["id"]: M.live_payload(db, m["id"])["innings"] for m in recent}
    return render_template("index.html", live=live, upcoming=upcoming, recent=recent,
                           recent_scores=recent_scores, table=M.points_table(db))


def _match_context(db, match_id):
    m = M.get_match(db, match_id)
    if not m:
        abort(404)
    cards = [M.build_scorecard(db, i) for i in M.get_innings(db, match_id)]
    commentary = []
    for c in reversed(cards):
        for b in reversed(M.innings_balls(db, c["innings"]["id"])[-120:]):
            commentary.append({"innings": c["innings"]["innings_number"],
                               "over": f"{b['over_number']}.{b['ball_number']}",
                               "label": M.ball_label(b), "kind": M.ball_kind(b), "text": b["commentary"]})
    return {"m": m, "cards": cards, "commentary": commentary[:150], "live": M.live_payload(db, match_id)}


@app.route("/match/<int:match_id>")
def match_page(match_id):
    return render_template("scorecard.html", **_match_context(get_db(), match_id))


@app.route("/match/<int:match_id>/partial")
def match_partial(match_id):
    html = cached(("partial", match_id),
                  lambda: render_template("_scorecard_body.html", **_match_context(get_db(), match_id)))
    return Response(html, mimetype="text/html")


@app.route("/teams")
def teams():
    db = get_db()
    rows = db.execute("SELECT t.*, (SELECT COUNT(*) FROM players p WHERE p.team_id=t.id) AS squad "
                      "FROM teams t ORDER BY t.name").fetchall()
    return render_template("teams.html", teams=rows, team=None)


@app.route("/team/<int:team_id>")
def team_page(team_id):
    db = get_db()
    team = db.execute("SELECT * FROM teams WHERE id=?", (team_id,)).fetchone()
    if not team:
        abort(404)
    players = M.team_players(db, team_id)
    matches = db.execute(M.MATCH_SQL + " WHERE m.team1_id=? OR m.team2_id=? ORDER BY m.match_date",
                         (team_id, team_id)).fetchall()
    return render_template("teams.html", teams=None, team=team, players=players, matches=matches)


@app.route("/player/<int:player_id>")
def player_page(player_id):
    detail = M.player_detail(get_db(), player_id)
    if not detail:
        abort(404)
    return render_template("player_profile.html", **detail)


@app.route("/leaderboard")
def leaderboard():
    return render_template("leaderboard.html", lb=M.leaderboard(get_db()))


# ----------------------------------------------------------------------------
# public JSON API
# ----------------------------------------------------------------------------
@app.route("/api/match/<int:match_id>/live")
def api_live(match_id):
    def build():
        payload = M.live_payload(get_db(), match_id)
        return None if payload is None else json.dumps(payload)
    body = cached(("live", match_id), build)
    if body is None:
        return jsonify(error="Match not found"), 404
    resp = Response(body, mimetype="application/json")
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ----------------------------------------------------------------------------
# admin: auth
# ----------------------------------------------------------------------------
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        if check_password_hash(ADMIN_HASH, request.form.get("password", "")):
            session.clear()
            session["admin"] = True
            session.permanent = False
            flash("Welcome back, admin.", "success")
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/admin") else url_for("admin_dashboard"))
        flash("Incorrect password.", "error")
    return render_template("admin_login.html", default_pw=(ADMIN_PASSWORD == DEFAULT_PASSWORD))


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))


# ----------------------------------------------------------------------------
# admin: dashboard & CRUD
# ----------------------------------------------------------------------------
@app.route("/admin")
@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    db = get_db()
    players = db.execute("SELECT p.*, t.short_name AS team_short FROM players p JOIN teams t ON t.id=p.team_id "
                         "ORDER BY t.name, p.id").fetchall()
    return render_template("admin_dashboard.html", teams=db.execute("SELECT * FROM teams ORDER BY name").fetchall(),
                           players=players, matches=M.list_matches(db, order="DESC"), roles=M.ROLES)


def _back():
    return redirect(url_for("admin_dashboard") + (request.form.get("tab") and "#" + request.form["tab"] or ""))


@app.route("/admin/settings", methods=["POST"])
@admin_required
def admin_settings():
    db = get_db()
    cur = db.execute("SELECT * FROM tournament_settings WHERE id=1").fetchone()
    name = request.form.get("tournament_name", "").strip()
    short = request.form.get("short_title", "").strip()
    season = request.form.get("season", "").strip()
    if not name or not short:
        flash("Tournament name and short title are required.", "error")
        return _back()
    try:
        logo = save_image(request.files.get("logo"), "tournament")
    except ValueError as exc:
        flash(str(exc), "error")
        return _back()
    if logo:
        delete_image(cur["logo"])
    db.execute("UPDATE tournament_settings SET tournament_name=?, short_title=?, season=?, logo=? WHERE id=1",
               (name[:80], short[:12], season[:20], logo or cur["logo"]))
    db.commit()
    flash("Tournament settings updated.", "success")
    return _back()


@app.route("/admin/team/save", methods=["POST"])
@admin_required
def admin_team_save():
    db = get_db()
    tid = request.form.get("id", type=int)
    name = request.form.get("name", "").strip()
    short = request.form.get("short_name", "").strip().upper()
    if not name or not short:
        flash("Team name and short name are required.", "error")
        return _back()
    try:
        logo = save_image(request.files.get("logo"), "teams")
    except ValueError as exc:
        flash(str(exc), "error")
        return _back()
    try:
        if tid:
            old = db.execute("SELECT * FROM teams WHERE id=?", (tid,)).fetchone()
            if not old:
                abort(404)
            db.execute("UPDATE teams SET name=?, short_name=?, logo=? WHERE id=?",
                       (name[:60], short[:5], logo or old["logo"], tid))
            if logo:
                delete_image(old["logo"])
            flash(f"Team '{name}' updated.", "success")
        else:
            db.execute("INSERT INTO teams (name, short_name, logo) VALUES (?,?,?)", (name[:60], short[:5], logo))
            flash(f"Team '{name}' added.", "success")
        db.commit()
    except Exception as exc:
        db.rollback()
        delete_image(logo)
        flash("A team with that name already exists." if "UNIQUE" in str(exc) else f"Could not save team: {exc}",
              "error")
    return _back()


@app.route("/admin/team/<int:team_id>/delete", methods=["POST"])
@admin_required
def admin_team_delete(team_id):
    db = get_db()
    team = db.execute("SELECT * FROM teams WHERE id=?", (team_id,)).fetchone()
    if not team:
        abort(404)
    if db.execute("SELECT 1 FROM matches WHERE team1_id=? OR team2_id=?", (team_id, team_id)).fetchone():
        flash("This team has matches scheduled or played. Delete those matches first.", "error")
        return _back()
    for p in M.team_players(db, team_id):
        delete_image(p["photo"])
    db.execute("DELETE FROM players WHERE team_id=?", (team_id,))
    db.execute("DELETE FROM teams WHERE id=?", (team_id,))
    db.commit()
    delete_image(team["logo"])
    flash(f"Team '{team['name']}' and its players were deleted.", "success")
    return _back()


@app.route("/admin/player/save", methods=["POST"])
@admin_required
def admin_player_save():
    db = get_db()
    pid = request.form.get("id", type=int)
    team_id = request.form.get("team_id", type=int)
    name = request.form.get("name", "").strip()
    role = request.form.get("role", "Batsman")
    if not name or not team_id or role not in M.ROLES:
        flash("Player name, team and a valid role are required.", "error")
        return _back()
    if not db.execute("SELECT 1 FROM teams WHERE id=?", (team_id,)).fetchone():
        flash("Selected team does not exist.", "error")
        return _back()
    try:
        photo = save_image(request.files.get("photo"), "players")
    except ValueError as exc:
        flash(str(exc), "error")
        return _back()
    if pid:
        old = db.execute("SELECT * FROM players WHERE id=?", (pid,)).fetchone()
        if not old:
            abort(404)
        if old["team_id"] != team_id and db.execute(
                "SELECT 1 FROM balls WHERE striker_id=? OR non_striker_id=? OR bowler_id=? LIMIT 1",
                (pid, pid, pid)).fetchone():
            delete_image(photo)
            flash("This player already appears in scored matches, so the team cannot be changed.", "error")
            return _back()
        db.execute("UPDATE players SET team_id=?, name=?, role=?, photo=? WHERE id=?",
                   (team_id, name[:60], role, photo or old["photo"], pid))
        if photo:
            delete_image(old["photo"])
        flash(f"Player '{name}' updated.", "success")
    else:
        db.execute("INSERT INTO players (team_id, name, role, photo) VALUES (?,?,?,?)",
                   (team_id, name[:60], role, photo))
        flash(f"Player '{name}' added.", "success")
    db.commit()
    return _back()


@app.route("/admin/player/<int:player_id>/delete", methods=["POST"])
@admin_required
def admin_player_delete(player_id):
    db = get_db()
    p = db.execute("SELECT * FROM players WHERE id=?", (player_id,)).fetchone()
    if not p:
        abort(404)
    if db.execute("SELECT 1 FROM balls WHERE striker_id=? OR non_striker_id=? OR bowler_id=? LIMIT 1",
                  (player_id, player_id, player_id)).fetchone() or \
            db.execute("SELECT 1 FROM matches WHERE man_of_the_match_id=?", (player_id,)).fetchone():
        flash("This player appears in match records and cannot be deleted.", "error")
        return _back()
    db.execute("DELETE FROM players WHERE id=?", (player_id,))
    db.commit()
    delete_image(p["photo"])
    flash(f"Player '{p['name']}' deleted.", "success")
    return _back()


def _parse_dt(raw):
    try:
        return datetime.strptime((raw or "").replace("T", " "), "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return None


@app.route("/admin/match/save", methods=["POST"])
@admin_required
def admin_match_save():
    db = get_db()
    mid = request.form.get("id", type=int)
    t1, t2 = request.form.get("team1_id", type=int), request.form.get("team2_id", type=int)
    overs = request.form.get("total_overs", type=int)
    when = _parse_dt(request.form.get("match_date"))
    venue = request.form.get("venue", "").strip() or "TBA"
    if not t1 or not t2 or t1 == t2:
        flash("Pick two different teams.", "error")
    elif not overs or not 1 <= overs <= 50:
        flash("Overs must be between 1 and 50.", "error")
    elif not when:
        flash("Enter a valid match date and time.", "error")
    else:
        if mid:
            m = db.execute("SELECT status FROM matches WHERE id=?", (mid,)).fetchone()
            if not m or m["status"] != "Upcoming":
                flash("Only upcoming matches can be edited.", "error")
                return _back()
            db.execute("UPDATE matches SET team1_id=?, team2_id=?, match_date=?, venue=?, total_overs=? WHERE id=?",
                       (t1, t2, when, venue[:80], overs, mid))
            flash("Match updated.", "success")
        else:
            db.execute("INSERT INTO matches (team1_id, team2_id, match_date, venue, total_overs) VALUES (?,?,?,?,?)",
                       (t1, t2, when, venue[:80], overs))
            flash("Match scheduled.", "success")
        db.commit()
    return _back()


@app.route("/admin/match/<int:match_id>/delete", methods=["POST"])
@admin_required
def admin_match_delete(match_id):
    db = get_db()
    m = M.get_match(db, match_id)
    if not m:
        abort(404)
    db.execute("DELETE FROM matches WHERE id=?", (match_id,))
    db.commit()
    M.recalc_team_stats(db)
    M.recompute_player_stats(db)
    flash("Match deleted and standings recalculated.", "success")
    return _back()


@app.route("/admin/match/<int:match_id>/start", methods=["POST"])
@admin_required
def admin_match_start(match_id):
    db = get_db()
    try:
        M.start_match(db, match_id, request.form.get("toss_winner_id", type=int), request.form.get("elected_to"))
    except M.ScoringError as exc:
        db.rollback()
        flash(str(exc), "error")
        return _back()
    flash("Match is now live. Select the openers and opening bowler to begin scoring.", "success")
    return redirect(url_for("admin_scorer", match_id=match_id))


# ----------------------------------------------------------------------------
# admin: live scorer
# ----------------------------------------------------------------------------
@app.route("/admin/scorer/<int:match_id>")
@admin_required
def admin_scorer(match_id):
    db = get_db()
    m = M.get_match(db, match_id)
    if not m:
        abort(404)
    if m["status"] == "Upcoming":
        flash("Set the toss and start the match before scoring.", "error")
        return redirect(url_for("admin_dashboard"))
    return render_template("admin_scorer.html", m=m, wicket_types=M.WICKET_TYPES)


@app.route("/admin/scorer/<int:match_id>/state")
@admin_required
def scorer_state_api(match_id):
    return jsonify(M.scorer_state(get_db(), match_id))


def _live_innings(db, match_id):
    m = M.get_match(db, match_id)
    if not m or m["status"] != "Live":
        raise M.ScoringError("Match is not live.")
    inn = M.current_innings(db, match_id)
    if not inn:
        raise M.ScoringError("Match has no innings yet.")
    return inn


def _int(v):
    return int(v) if v not in (None, "", "null") else None


@app.route("/admin/scorer/<int:match_id>/setup", methods=["POST"])
@admin_required
@scorer_api
def scorer_setup(match_id):
    db = get_db()
    inn = _live_innings(db, match_id)
    d = request.get_json(silent=True) or {}
    M.set_crease(db, inn["id"], _int(d.get("striker_id")), _int(d.get("non_striker_id")), _int(d.get("bowler_id")))
    return jsonify(M.scorer_state(db, match_id))


@app.route("/admin/scorer/<int:match_id>/ball", methods=["POST"])
@admin_required
@scorer_api
def scorer_ball(match_id):
    db = get_db()
    inn = _live_innings(db, match_id)
    reason = M.add_ball(db, inn["id"], request.get_json(silent=True) or {})
    state = M.scorer_state(db, match_id)
    state["over_reason"] = reason
    return jsonify(state)


@app.route("/admin/scorer/<int:match_id>/undo", methods=["POST"])
@admin_required
@scorer_api
def scorer_undo(match_id):
    db = get_db()
    inn = _live_innings(db, match_id)
    M.undo_last_ball(db, inn["id"])
    return jsonify(M.scorer_state(db, match_id))


@app.route("/admin/scorer/<int:match_id>/swap", methods=["POST"])
@admin_required
@scorer_api
def scorer_swap(match_id):
    db = get_db()
    inn = _live_innings(db, match_id)
    M.set_crease(db, inn["id"], inn["non_striker_id"], inn["striker_id"], inn["bowler_id"])
    return jsonify(M.scorer_state(db, match_id))


@app.route("/admin/scorer/<int:match_id>/end_innings", methods=["POST"])
@admin_required
@scorer_api
def scorer_end_innings(match_id):
    db = get_db()
    inn = _live_innings(db, match_id)
    if inn["innings_number"] == 2:
        raise M.ScoringError("This is the final innings. Use Finish Match.")
    M.end_innings(db, match_id)
    return jsonify(M.scorer_state(db, match_id))


@app.route("/admin/scorer/<int:match_id>/finish", methods=["POST"])
@admin_required
@scorer_api
def scorer_finish(match_id):
    db = get_db()
    _live_innings(db, match_id)
    d = request.get_json(silent=True) or {}
    summary = M.finish_match(db, match_id, _int(d.get("mom_id")))
    return jsonify(ok=True, summary=summary, redirect=url_for("match_page", match_id=match_id))


# ----------------------------------------------------------------------------
# errors
# ----------------------------------------------------------------------------
@app.errorhandler(404)
def not_found(_e):
    if request.path.startswith("/api/"):
        return jsonify(error="Not found"), 404
    return render_template("error.html", code=404, message="We couldn't find that page."), 404


@app.errorhandler(413)
def too_large(_e):
    flash("That file is too large (max 4 MB).", "error")
    return redirect(request.referrer or url_for("index"))


@app.errorhandler(500)
def server_error(_e):
    return render_template("error.html", code=500, message="Something went wrong on our side."), 500


def bootstrap():
    db = M.connect()
    M.init_db(db)
    db.close()


bootstrap()

if __name__ == "__main__":
    if ADMIN_PASSWORD == DEFAULT_PASSWORD:
        print("* Admin password is the default 'admin123'. Set ADMIN_PASSWORD before going live.")
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=os.environ.get("FLASK_DEBUG") == "1")
