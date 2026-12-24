"""Database schema, scoring engine and stats helpers for the Cricket Tournament app.

Conventions
-----------
* Ball totals: total = runs + 1 for Wide / No-Ball (the penalty run), else total = runs.
  - Wide:     runs = additional runs run on the wide (penalty run added automatically)
  - No-Ball:  runs = runs hit off the bat (penalty run added automatically)
  - Bye/Leg-Bye: runs = byes / leg-byes
* over_number is 0-based; ball_number is the delivery number within the over (1-6),
  so "3.4" means the 4th delivery of the 4th over. Extras carry the delivery number
  that is being re-bowled.
* teams.overs_faced / overs_bowled store TRUE decimal overs (balls / 6).
"""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("CRICKET_DB", os.path.join(BASE_DIR, "cricket.db"))

EXTRA_TYPES = ("None", "Wide", "No-Ball", "Bye", "Leg-Bye")
WICKET_TYPES = ("Bowled", "Caught", "LBW", "Run Out", "Stumped", "Hit Wicket")
ROLES = ("Batsman", "Bowler", "All-rounder", "Wicketkeeper")
LEGAL_TYPES = ("None", "Bye", "Leg-Bye")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tournament_settings (
    id INTEGER PRIMARY KEY,
    tournament_name TEXT NOT NULL DEFAULT 'Local Cricket League',
    short_title TEXT NOT NULL DEFAULT 'LCL',
    logo TEXT,
    season TEXT NOT NULL DEFAULT '2026'
);
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    short_name TEXT NOT NULL,
    logo TEXT,
    matches_played INTEGER DEFAULT 0,
    won INTEGER DEFAULT 0,
    lost INTEGER DEFAULT 0,
    tied INTEGER DEFAULT 0,
    points INTEGER DEFAULT 0,
    runs_scored INTEGER DEFAULT 0,
    overs_faced REAL DEFAULT 0,
    runs_conceded INTEGER DEFAULT 0,
    overs_bowled REAL DEFAULT 0,
    net_run_rate REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL REFERENCES teams(id),
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'Batsman',
    photo TEXT,
    matches INTEGER DEFAULT 0,
    runs_scored INTEGER DEFAULT 0,
    balls_faced INTEGER DEFAULT 0,
    fours INTEGER DEFAULT 0,
    sixes INTEGER DEFAULT 0,
    wickets_taken INTEGER DEFAULT 0,
    runs_conceded INTEGER DEFAULT 0,
    balls_bowled INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team1_id INTEGER NOT NULL REFERENCES teams(id),
    team2_id INTEGER NOT NULL REFERENCES teams(id),
    match_date TEXT NOT NULL,
    venue TEXT NOT NULL DEFAULT 'TBA',
    total_overs INTEGER NOT NULL DEFAULT 10,
    status TEXT NOT NULL DEFAULT 'Upcoming',
    toss_winner_id INTEGER REFERENCES teams(id),
    elected_to TEXT,
    winner_id INTEGER REFERENCES teams(id),
    result_summary TEXT,
    man_of_the_match_id INTEGER REFERENCES players(id)
);
CREATE TABLE IF NOT EXISTS innings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    innings_number INTEGER NOT NULL,
    batting_team_id INTEGER NOT NULL REFERENCES teams(id),
    bowling_team_id INTEGER NOT NULL REFERENCES teams(id),
    total_runs INTEGER DEFAULT 0,
    wickets INTEGER DEFAULT 0,
    balls_bowled INTEGER DEFAULT 0,
    extras INTEGER DEFAULT 0,
    striker_id INTEGER REFERENCES players(id),
    non_striker_id INTEGER REFERENCES players(id),
    bowler_id INTEGER REFERENCES players(id),
    is_complete INTEGER DEFAULT 0,
    UNIQUE(match_id, innings_number)
);
CREATE TABLE IF NOT EXISTS balls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    innings_id INTEGER NOT NULL REFERENCES innings(id) ON DELETE CASCADE,
    over_number INTEGER NOT NULL,
    ball_number INTEGER NOT NULL,
    striker_id INTEGER NOT NULL REFERENCES players(id),
    non_striker_id INTEGER NOT NULL REFERENCES players(id),
    bowler_id INTEGER NOT NULL REFERENCES players(id),
    runs INTEGER NOT NULL DEFAULT 0,
    extra_type TEXT NOT NULL DEFAULT 'None',
    is_wicket INTEGER NOT NULL DEFAULT 0,
    wicket_type TEXT,
    player_out_id INTEGER REFERENCES players(id),
    fielder TEXT,
    commentary TEXT
);
CREATE INDEX IF NOT EXISTS idx_balls_innings ON balls(innings_id, id);
CREATE INDEX IF NOT EXISTS idx_players_team ON players(team_id);
"""


class ScoringError(Exception):
    """Raised for invalid scoring / admin actions; message is shown to the user."""


# ----------------------------------------------------------------------------
# connection / init
# ----------------------------------------------------------------------------
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.DatabaseError:
        pass
    return conn


def init_db(db):
    db.executescript(SCHEMA)
    if not db.execute("SELECT 1 FROM tournament_settings WHERE id=1").fetchone():
        db.execute("INSERT INTO tournament_settings (id) VALUES (1)")
    db.commit()


# ----------------------------------------------------------------------------
# small formatting / maths helpers
# ----------------------------------------------------------------------------
def fmt_overs(balls):
    balls = int(balls or 0)
    return f"{balls // 6}.{balls % 6}"


def strike_rate(runs, balls):
    return round(runs * 100.0 / balls, 2) if balls else 0.0


def economy(runs, balls):
    return round(runs * 6.0 / balls, 2) if balls else 0.0


def average(num, den):
    return round(num / den, 2) if den else None


def ball_total(b):
    return b["runs"] + (1 if b["extra_type"] in ("Wide", "No-Ball") else 0)


def bowler_charge(b):
    t = b["extra_type"]
    if t == "None":
        return b["runs"]
    if t in ("Wide", "No-Ball"):
        return b["runs"] + 1
    return 0


def extra_amount(b):
    t = b["extra_type"]
    if t == "Wide":
        return b["runs"] + 1
    if t == "No-Ball":
        return 1
    if t in ("Bye", "Leg-Bye"):
        return b["runs"]
    return 0


def is_legal(b):
    return b["extra_type"] in LEGAL_TYPES


def bat_runs_of(b):
    return b["runs"] if b["extra_type"] in ("None", "No-Ball") else 0


def ball_label(b):
    t, r = b["extra_type"], b["runs"]
    if t == "Wide":
        s = "Wd" + (str(r) if r else "")
    elif t == "No-Ball":
        s = "Nb" + (f"+{r}" if r else "")
    elif t == "Bye":
        s = f"{r}b"
    elif t == "Leg-Bye":
        s = f"{r}lb"
    else:
        s = str(r)
    if b["is_wicket"]:
        s = "W" if t == "None" and r == 0 else s + "W"
    return s


def ball_kind(b):
    if b["is_wicket"]:
        return "wicket"
    if b["extra_type"] != "None":
        return "extra"
    if b["runs"] == 6:
        return "six"
    if b["runs"] == 4:
        return "four"
    return "dot" if b["runs"] == 0 else "run"


# ----------------------------------------------------------------------------
# lookups
# ----------------------------------------------------------------------------
MATCH_SQL = """
SELECT m.*, t1.name AS t1_name, t1.short_name AS t1_short, t1.logo AS t1_logo,
       t2.name AS t2_name, t2.short_name AS t2_short, t2.logo AS t2_logo,
       tw.name AS toss_winner_name, w.name AS winner_name,
       mp.name AS mom_name
FROM matches m
JOIN teams t1 ON t1.id = m.team1_id
JOIN teams t2 ON t2.id = m.team2_id
LEFT JOIN teams tw ON tw.id = m.toss_winner_id
LEFT JOIN teams w ON w.id = m.winner_id
LEFT JOIN players mp ON mp.id = m.man_of_the_match_id
"""


def get_match(db, match_id):
    return db.execute(MATCH_SQL + " WHERE m.id=?", (match_id,)).fetchone()


def list_matches(db, status=None, order="ASC", limit=None):
    sql = MATCH_SQL
    args = []
    if status:
        sql += " WHERE m.status=?"
        args.append(status)
    sql += f" ORDER BY m.match_date {order}, m.id {order}"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return db.execute(sql, args).fetchall()


def get_innings(db, match_id):
    return db.execute("SELECT i.*, t.name AS bat_name, t.short_name AS bat_short, t.logo AS bat_logo,"
                      " b.name AS bowl_name, b.short_name AS bowl_short "
                      "FROM innings i JOIN teams t ON t.id=i.batting_team_id "
                      "JOIN teams b ON b.id=i.bowling_team_id "
                      "WHERE i.match_id=? ORDER BY i.innings_number", (match_id,)).fetchall()


def get_innings_by_id(db, innings_id):
    return db.execute("SELECT * FROM innings WHERE id=?", (innings_id,)).fetchone()


def current_innings(db, match_id):
    return db.execute("SELECT * FROM innings WHERE match_id=? ORDER BY innings_number DESC LIMIT 1",
                      (match_id,)).fetchone()


def players_map(db, *team_ids):
    marks = ",".join("?" * len(team_ids))
    rows = db.execute(f"SELECT * FROM players WHERE team_id IN ({marks}) ORDER BY id", team_ids).fetchall()
    return {r["id"]: r for r in rows}


def team_players(db, team_id):
    return db.execute("SELECT * FROM players WHERE team_id=? ORDER BY id", (team_id,)).fetchall()


def max_wickets(db, team_id):
    n = db.execute("SELECT COUNT(*) FROM players WHERE team_id=?", (team_id,)).fetchone()[0]
    return max(1, min(10, n - 1))


def innings_balls(db, innings_id):
    return db.execute("SELECT * FROM balls WHERE innings_id=? ORDER BY id", (innings_id,)).fetchall()


# ----------------------------------------------------------------------------
# innings maintenance
# ----------------------------------------------------------------------------
def refresh_innings(db, innings_id):
    """Recompute denormalised innings totals from the ball log."""
    rows = innings_balls(db, innings_id)
    runs = sum(ball_total(b) for b in rows)
    wk = sum(1 for b in rows if b["is_wicket"])
    legal = sum(1 for b in rows if is_legal(b))
    ex = sum(extra_amount(b) for b in rows)
    db.execute("UPDATE innings SET total_runs=?, wickets=?, balls_bowled=?, extras=? WHERE id=?",
               (runs, wk, legal, ex, innings_id))
    return get_innings_by_id(db, innings_id)


def start_match(db, match_id, toss_winner_id, elected_to):
    m = get_match(db, match_id)
    if not m:
        raise ScoringError("Match not found.")
    if m["status"] != "Upcoming":
        raise ScoringError("Only upcoming matches can be started.")
    if toss_winner_id not in (m["team1_id"], m["team2_id"]):
        raise ScoringError("Toss winner must be one of the two teams.")
    if elected_to not in ("Bat", "Bowl"):
        raise ScoringError("Choose whether the toss winner elected to bat or bowl.")
    for tid in (m["team1_id"], m["team2_id"]):
        if len(team_players(db, tid)) < 2:
            raise ScoringError("Both teams need at least 2 players before a match can start.")
    other = m["team2_id"] if toss_winner_id == m["team1_id"] else m["team1_id"]
    bat, bowl = (toss_winner_id, other) if elected_to == "Bat" else (other, toss_winner_id)
    db.execute("UPDATE matches SET status='Live', toss_winner_id=?, elected_to=? WHERE id=?",
               (toss_winner_id, elected_to, match_id))
    db.execute("INSERT INTO innings (match_id, innings_number, batting_team_id, bowling_team_id) VALUES (?,?,?,?)",
               (match_id, 1, bat, bowl))
    db.commit()


def dismissed_ids(db, innings_id):
    return {r[0] for r in db.execute(
        "SELECT player_out_id FROM balls WHERE innings_id=? AND is_wicket=1 AND player_out_id IS NOT NULL",
        (innings_id,))}


def available_batsmen(db, innings):
    out = dismissed_ids(db, innings["id"])
    at_crease = {innings["striker_id"], innings["non_striker_id"]}
    return [p for p in team_players(db, innings["batting_team_id"])
            if p["id"] not in out and p["id"] not in at_crease]


def set_crease(db, innings_id, striker_id, non_striker_id, bowler_id):
    inn = get_innings_by_id(db, innings_id)
    if inn["is_complete"]:
        raise ScoringError("This innings is already complete.")
    bat = {p["id"] for p in team_players(db, inn["batting_team_id"])}
    bowl = {p["id"] for p in team_players(db, inn["bowling_team_id"])}
    out = dismissed_ids(db, innings_id)
    if striker_id is not None and (striker_id not in bat or striker_id in out):
        raise ScoringError("Invalid striker selected.")
    if non_striker_id is not None and (non_striker_id not in bat or non_striker_id in out):
        raise ScoringError("Invalid non-striker selected.")
    if striker_id and striker_id == non_striker_id:
        raise ScoringError("Striker and non-striker must be different players.")
    if bowler_id is not None:
        if bowler_id not in bowl:
            raise ScoringError("Invalid bowler selected.")
        if inn["balls_bowled"] > 0 and inn["balls_bowled"] % 6 == 0:
            last = db.execute("SELECT bowler_id FROM balls WHERE innings_id=? ORDER BY id DESC LIMIT 1",
                              (innings_id,)).fetchone()
            if last and last["bowler_id"] == bowler_id:
                raise ScoringError("The same bowler cannot bowl two consecutive overs.")
    db.execute("UPDATE innings SET striker_id=?, non_striker_id=?, bowler_id=? WHERE id=?",
               (striker_id, non_striker_id, bowler_id, innings_id))
    db.commit()


def innings_over_reason(db, innings):
    m = db.execute("SELECT * FROM matches WHERE id=?", (innings["match_id"],)).fetchone()
    if innings["wickets"] >= max_wickets(db, innings["batting_team_id"]):
        return "All out"
    if innings["balls_bowled"] >= m["total_overs"] * 6:
        return "Overs completed"
    if innings["innings_number"] == 2:
        first = db.execute("SELECT total_runs FROM innings WHERE match_id=? AND innings_number=1",
                           (innings["match_id"],)).fetchone()
        if first and innings["total_runs"] > first["total_runs"]:
            return "Target achieved"
    return None


def _describe(db_names, b_striker, b_bowler, d, out_name):
    t, r = d["extra_type"], d["runs"]
    if t == "Wide":
        what = "wide" + (f" + {r} run{'s' if r != 1 else ''}" if r else "")
    elif t == "No-Ball":
        what = "no-ball" + (f", {r} run{'s' if r != 1 else ''} off the bat" if r else "")
    elif t == "Bye":
        what = f"{r} bye{'s' if r != 1 else ''}"
    elif t == "Leg-Bye":
        what = f"{r} leg-bye{'s' if r != 1 else ''}"
    elif r == 4:
        what = "FOUR!"
    elif r == 6:
        what = "SIX!"
    elif r == 0:
        what = "no run"
    else:
        what = f"{r} run{'s' if r != 1 else ''}"
    text = f"{b_bowler} to {b_striker}, {what}"
    if d["is_wicket"]:
        text += f" - OUT! {out_name} {d['wicket_type'].lower()}"
        if d.get("fielder"):
            text += f" ({d['fielder']})"
    return text


def add_ball(db, innings_id, data):
    """Record one delivery. `data` keys: runs, extra_type, is_wicket, wicket_type,
    player_out ('striker'|'non_striker'), fielder, next_batsman_id, commentary."""
    inn = refresh_innings(db, innings_id)
    m = db.execute("SELECT * FROM matches WHERE id=?", (inn["match_id"],)).fetchone()
    if m["status"] != "Live":
        raise ScoringError("Match is not live.")
    if inn["is_complete"]:
        raise ScoringError("This innings is complete.")
    reason = innings_over_reason(db, inn)
    if reason:
        raise ScoringError(f"Innings is over ({reason}). Use End Innings / Finish Match.")
    s, n, bw = inn["striker_id"], inn["non_striker_id"], inn["bowler_id"]
    if not s or not n or not bw:
        raise ScoringError("Select striker, non-striker and bowler before scoring.")

    try:
        runs = int(data.get("runs", 0))
    except (TypeError, ValueError):
        raise ScoringError("Invalid runs value.")
    if runs < 0 or runs > 7:
        raise ScoringError("Runs must be between 0 and 7.")
    extra = data.get("extra_type") or "None"
    if extra not in EXTRA_TYPES:
        raise ScoringError("Invalid extra type.")
    is_w = bool(data.get("is_wicket"))
    wtype = data.get("wicket_type") if is_w else None
    out_id = None
    next_id = data.get("next_batsman_id")
    next_id = int(next_id) if next_id not in (None, "", "null") else None
    if is_w:
        if wtype not in WICKET_TYPES:
            raise ScoringError("Choose a valid dismissal type.")
        if extra == "Wide" and wtype not in ("Stumped", "Run Out", "Hit Wicket"):
            raise ScoringError("Only stumped, run out or hit wicket are possible off a wide.")
        if extra == "No-Ball" and wtype != "Run Out":
            raise ScoringError("Only a run out is possible off a no-ball.")
        who = data.get("player_out") or "striker"
        if who == "non_striker" and wtype != "Run Out":
            raise ScoringError("Only a run out can dismiss the non-striker.")
        out_id = n if who == "non_striker" else s
        if inn["wickets"] + 1 < max_wickets(db, inn["batting_team_id"]):
            pool = {p["id"] for p in available_batsmen(db, inn)}
            if next_id is None or next_id not in pool:
                raise ScoringError("Select the next batsman.")
        else:
            next_id = None

    legal_before = inn["balls_bowled"]
    pm = players_map(db, inn["batting_team_id"], inn["bowling_team_id"])
    rec = {"runs": runs, "extra_type": extra, "is_wicket": int(is_w), "wicket_type": wtype,
           "fielder": (data.get("fielder") or "").strip()[:60] or None}
    text = (data.get("commentary") or "").strip()[:240]
    if not text:
        text = _describe(pm, pm[s]["name"], pm[bw]["name"], rec, pm[out_id]["name"] if out_id else "")
    over_no, ball_no = legal_before // 6, legal_before % 6 + 1
    db.execute("INSERT INTO balls (innings_id, over_number, ball_number, striker_id, non_striker_id, bowler_id,"
               " runs, extra_type, is_wicket, wicket_type, player_out_id, fielder, commentary)"
               " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (innings_id, over_no, ball_no, s, n, bw, runs, extra, int(is_w), wtype, out_id,
                rec["fielder"], text))

    ns, nn = s, n
    if runs % 2 == 1:
        ns, nn = nn, ns
    if is_w:
        if ns == out_id:
            ns = next_id
        elif nn == out_id:
            nn = next_id
    new_bowler = bw
    if extra in LEGAL_TYPES and (legal_before + 1) % 6 == 0:
        ns, nn = nn, ns
        new_bowler = None
    db.execute("UPDATE innings SET striker_id=?, non_striker_id=?, bowler_id=? WHERE id=?",
               (ns, nn, new_bowler, innings_id))
    inn = refresh_innings(db, innings_id)
    db.commit()
    recompute_player_stats(db)
    return innings_over_reason(db, inn)


def undo_last_ball(db, innings_id):
    inn = get_innings_by_id(db, innings_id)
    last = db.execute("SELECT * FROM balls WHERE innings_id=? ORDER BY id DESC LIMIT 1", (innings_id,)).fetchone()
    if not last:
        raise ScoringError("No balls to undo in this innings.")
    db.execute("DELETE FROM balls WHERE id=?", (last["id"],))
    db.execute("UPDATE innings SET striker_id=?, non_striker_id=?, bowler_id=?, is_complete=0 WHERE id=?",
               (last["striker_id"], last["non_striker_id"], last["bowler_id"], innings_id))
    refresh_innings(db, innings_id)
    db.commit()
    recompute_player_stats(db)
    return last


def end_innings(db, match_id):
    """Close the current innings. After innings 1 this opens innings 2."""
    inn = current_innings(db, match_id)
    if not inn:
        raise ScoringError("Match has not started.")
    if inn["is_complete"]:
        raise ScoringError("Innings already ended.")
    refresh_innings(db, inn["id"])
    db.execute("UPDATE innings SET is_complete=1, striker_id=NULL, non_striker_id=NULL, bowler_id=NULL WHERE id=?",
               (inn["id"],))
    if inn["innings_number"] == 1:
        db.execute("INSERT INTO innings (match_id, innings_number, batting_team_id, bowling_team_id) VALUES (?,?,?,?)",
                   (match_id, 2, inn["bowling_team_id"], inn["batting_team_id"]))
    db.commit()
    return inn["innings_number"]


def auto_man_of_match(db, match_id):
    best, best_score = None, -1
    for inn in get_innings(db, match_id):
        for b in innings_balls(db, inn["id"]):
            pass
    scores = {}
    for inn in get_innings(db, match_id):
        for b in innings_balls(db, inn["id"]):
            scores[b["striker_id"]] = scores.get(b["striker_id"], 0) + bat_runs_of(b)
            if b["is_wicket"] and b["wicket_type"] != "Run Out":
                scores[b["bowler_id"]] = scores.get(b["bowler_id"], 0) + 25
    for pid, sc in scores.items():
        if sc > best_score:
            best, best_score = pid, sc
    return best


def finish_match(db, match_id, mom_id=None):
    m = get_match(db, match_id)
    if not m or m["status"] != "Live":
        raise ScoringError("Only a live match can be finished.")
    inns = get_innings(db, match_id)
    if len(inns) < 2:
        raise ScoringError("Both innings must be played. End the first innings and score the second.")
    i1, i2 = inns[0], inns[1]
    i1, i2 = refresh_innings(db, i1["id"]), refresh_innings(db, i2["id"])
    if i2["balls_bowled"] == 0 and i2["total_runs"] == 0:
        raise ScoringError("Second innings has no balls yet. Score it before finishing.")
    t1, t2 = i1["batting_team_id"], i2["batting_team_id"]
    names = {m["team1_id"]: m["t1_name"], m["team2_id"]: m["t2_name"]}
    if i2["total_runs"] > i1["total_runs"]:
        winner = t2
        left = max_wickets(db, t2) - i2["wickets"]
        summary = f"{names[t2]} won by {left} wicket{'s' if left != 1 else ''}"
    elif i1["total_runs"] > i2["total_runs"]:
        winner = t1
        diff = i1["total_runs"] - i2["total_runs"]
        summary = f"{names[t1]} won by {diff} run{'s' if diff != 1 else ''}"
    else:
        winner, summary = None, "Match tied"
    if mom_id:
        ok = db.execute("SELECT 1 FROM players WHERE id=? AND team_id IN (?,?)",
                        (mom_id, m["team1_id"], m["team2_id"])).fetchone()
        if not ok:
            mom_id = None
    mom_id = mom_id or auto_man_of_match(db, match_id)
    db.execute("UPDATE innings SET is_complete=1, striker_id=NULL, non_striker_id=NULL, bowler_id=NULL "
               "WHERE match_id=?", (match_id,))
    db.execute("UPDATE matches SET status='Completed', winner_id=?, result_summary=?, man_of_the_match_id=? "
               "WHERE id=?", (winner, summary, mom_id, match_id))
    db.commit()
    recalc_team_stats(db)
    recompute_player_stats(db)
    return summary


# ----------------------------------------------------------------------------
# aggregate stats
# ----------------------------------------------------------------------------
def recalc_team_stats(db):
    """Rebuild the whole points table from completed matches (+2 win, +1 tie)."""
    db.execute("UPDATE teams SET matches_played=0, won=0, lost=0, tied=0, points=0, runs_scored=0,"
               " overs_faced=0, runs_conceded=0, overs_bowled=0, net_run_rate=0")
    for m in db.execute("SELECT * FROM matches WHERE status='Completed'").fetchall():
        for tid in (m["team1_id"], m["team2_id"]):
            db.execute("UPDATE teams SET matches_played=matches_played+1 WHERE id=?", (tid,))
        if m["winner_id"]:
            loser = m["team2_id"] if m["winner_id"] == m["team1_id"] else m["team1_id"]
            db.execute("UPDATE teams SET won=won+1, points=points+2 WHERE id=?", (m["winner_id"],))
            db.execute("UPDATE teams SET lost=lost+1 WHERE id=?", (loser,))
        else:
            db.execute("UPDATE teams SET tied=tied+1, points=points+1 WHERE id IN (?,?)",
                       (m["team1_id"], m["team2_id"]))
        for inn in db.execute("SELECT * FROM innings WHERE match_id=?", (m["id"],)).fetchall():
            # all-out sides are charged the full quota of overs (standard NRR rule)
            all_out = inn["wickets"] >= max_wickets(db, inn["batting_team_id"])
            overs = float(m["total_overs"]) if all_out else inn["balls_bowled"] / 6.0
            db.execute("UPDATE teams SET runs_scored=runs_scored+?, overs_faced=overs_faced+? WHERE id=?",
                       (inn["total_runs"], overs, inn["batting_team_id"]))
            db.execute("UPDATE teams SET runs_conceded=runs_conceded+?, overs_bowled=overs_bowled+? WHERE id=?",
                       (inn["total_runs"], overs, inn["bowling_team_id"]))
    for t in db.execute("SELECT * FROM teams").fetchall():
        nrr = 0.0
        if t["overs_faced"] > 0 and t["overs_bowled"] > 0:
            nrr = t["runs_scored"] / t["overs_faced"] - t["runs_conceded"] / t["overs_bowled"]
        db.execute("UPDATE teams SET net_run_rate=? WHERE id=?", (round(nrr, 3), t["id"]))
    db.commit()


def recompute_player_stats(db):
    db.execute("UPDATE players SET matches=0, runs_scored=0, balls_faced=0, fours=0, sixes=0,"
               " wickets_taken=0, runs_conceded=0, balls_bowled=0")
    for r in db.execute("""
        SELECT striker_id AS pid,
               SUM(CASE WHEN extra_type IN ('None','No-Ball') THEN runs ELSE 0 END) AS r,
               SUM(CASE WHEN extra_type != 'Wide' THEN 1 ELSE 0 END) AS b,
               SUM(CASE WHEN extra_type IN ('None','No-Ball') AND runs=4 THEN 1 ELSE 0 END) AS f,
               SUM(CASE WHEN extra_type IN ('None','No-Ball') AND runs=6 THEN 1 ELSE 0 END) AS s
        FROM balls GROUP BY striker_id"""):
        db.execute("UPDATE players SET runs_scored=?, balls_faced=?, fours=?, sixes=? WHERE id=?",
                   (r["r"], r["b"], r["f"], r["s"], r["pid"]))
    for r in db.execute("""
        SELECT bowler_id AS pid,
               SUM(CASE WHEN is_wicket=1 AND wicket_type!='Run Out' THEN 1 ELSE 0 END) AS w,
               SUM(CASE WHEN extra_type='None' THEN runs
                        WHEN extra_type IN ('Wide','No-Ball') THEN runs+1 ELSE 0 END) AS rc,
               SUM(CASE WHEN extra_type IN ('None','Bye','Leg-Bye') THEN 1 ELSE 0 END) AS bb
        FROM balls GROUP BY bowler_id"""):
        db.execute("UPDATE players SET wickets_taken=?, runs_conceded=?, balls_bowled=? WHERE id=?",
                   (r["w"], r["rc"], r["bb"], r["pid"]))
    for r in db.execute("""
        SELECT pid, COUNT(DISTINCT match_id) AS c FROM (
            SELECT b.striker_id AS pid, i.match_id FROM balls b JOIN innings i ON i.id=b.innings_id
            UNION ALL SELECT b.non_striker_id, i.match_id FROM balls b JOIN innings i ON i.id=b.innings_id
            UNION ALL SELECT b.bowler_id, i.match_id FROM balls b JOIN innings i ON i.id=b.innings_id
        ) GROUP BY pid"""):
        db.execute("UPDATE players SET matches=? WHERE id=?", (r["c"], r["pid"]))
    db.commit()


def points_table(db):
    return db.execute("SELECT * FROM teams ORDER BY points DESC, net_run_rate DESC, won DESC, name ASC").fetchall()


# ----------------------------------------------------------------------------
# per-innings statistics built from the ball log
# ----------------------------------------------------------------------------
def bat_stats(rows, pid):
    r = b = f = s = 0
    for x in rows:
        if x["striker_id"] == pid:
            if x["extra_type"] != "Wide":
                b += 1
            if x["extra_type"] in ("None", "No-Ball"):
                r += x["runs"]
                f += 1 if x["runs"] == 4 else 0
                s += 1 if x["runs"] == 6 else 0
    return {"runs": r, "balls": b, "fours": f, "sixes": s, "sr": strike_rate(r, b)}


def bowl_stats(rows, pid):
    legal = runs = wk = 0
    per_over = {}
    for x in rows:
        if x["bowler_id"] != pid:
            continue
        ch = bowler_charge(x)
        runs += ch
        po = per_over.setdefault(x["over_number"], [0, 0])
        po[1] += ch
        if is_legal(x):
            legal += 1
            po[0] += 1
        if x["is_wicket"] and x["wicket_type"] != "Run Out":
            wk += 1
    maidens = sum(1 for lg, ch in per_over.values() if lg == 6 and ch == 0)
    return {"balls": legal, "overs": fmt_overs(legal), "maidens": maidens, "runs": runs,
            "wickets": wk, "econ": economy(runs, legal)}


def dismissal_text(b, pm):
    t = b["wicket_type"]
    bowler = pm[b["bowler_id"]]["name"]
    f = b["fielder"]
    if t == "Bowled":
        return f"b {bowler}"
    if t == "Caught":
        return f"c {f} b {bowler}" if f else f"c & b {bowler}"
    if t == "LBW":
        return f"lbw b {bowler}"
    if t == "Stumped":
        return f"st {f} b {bowler}" if f else f"st b {bowler}"
    if t == "Hit Wicket":
        return f"hit wicket b {bowler}"
    return f"run out ({f})" if f else "run out"


def build_scorecard(db, inn):
    meta = inn  # row from get_innings(): carries team names / logos
    inn = get_innings_by_id(db, inn["id"])
    rows = innings_balls(db, inn["id"])
    pm = players_map(db, inn["batting_team_id"], inn["bowling_team_id"])
    order = []
    for x in rows:
        for pid in (x["striker_id"], x["non_striker_id"]):
            if pid not in order:
                order.append(pid)
    for pid in (inn["striker_id"], inn["non_striker_id"]):
        if pid and pid not in order:
            order.append(pid)
    outs = {x["player_out_id"]: x for x in rows if x["is_wicket"] and x["player_out_id"]}
    batting = []
    for pid in order:
        st = bat_stats(rows, pid)
        st.update(id=pid, name=pm[pid]["name"], photo=pm[pid]["photo"])
        if pid in outs:
            st["out"], st["dismissal"] = True, dismissal_text(outs[pid], pm)
        else:
            st["out"], st["dismissal"] = False, "not out"
        batting.append(st)
    yet = [p for p in team_players(db, inn["batting_team_id"]) if p["id"] not in order]
    ex = {"wides": 0, "noballs": 0, "byes": 0, "legbyes": 0}
    for x in rows:
        t = x["extra_type"]
        if t == "Wide":
            ex["wides"] += x["runs"] + 1
        elif t == "No-Ball":
            ex["noballs"] += 1
        elif t == "Bye":
            ex["byes"] += x["runs"]
        elif t == "Leg-Bye":
            ex["legbyes"] += x["runs"]
    ex["total"] = sum(ex.values())
    fow, running, wk = [], 0, 0
    for x in rows:
        running += ball_total(x)
        if x["is_wicket"]:
            wk += 1
            fow.append({"score": running, "wicket": wk, "player": pm[x["player_out_id"]]["name"],
                        "over": f"{x['over_number']}.{x['ball_number']}"})
    bowl_order = []
    for x in rows:
        if x["bowler_id"] not in bowl_order:
            bowl_order.append(x["bowler_id"])
    bowling = []
    for pid in bowl_order:
        st = bowl_stats(rows, pid)
        st.update(id=pid, name=pm[pid]["name"])
        bowling.append(st)
    return {"innings": inn, "meta": meta, "batting": batting, "yet_to_bat": yet, "extras": ex, "fow": fow,
            "bowling": bowling, "overs": fmt_overs(inn["balls_bowled"]),
            "run_rate": economy(inn["total_runs"], inn["balls_bowled"])}


# ----------------------------------------------------------------------------
# live payload (JSON API + scorer)
# ----------------------------------------------------------------------------
def _player_brief(pm, pid, rows, bowler=False):
    if not pid:
        return None
    st = bowl_stats(rows, pid) if bowler else bat_stats(rows, pid)
    st.update(id=pid, name=pm[pid]["name"], photo=pm[pid]["photo"])
    return st


def live_payload(db, match_id):
    m = get_match(db, match_id)
    if not m:
        return None
    inns = get_innings(db, match_id)
    out = {
        "match": {"id": m["id"], "status": m["status"], "venue": m["venue"], "total_overs": m["total_overs"],
                  "date": m["match_date"], "result_summary": m["result_summary"],
                  "team1": {"id": m["team1_id"], "name": m["t1_name"], "short": m["t1_short"], "logo": m["t1_logo"]},
                  "team2": {"id": m["team2_id"], "name": m["t2_name"], "short": m["t2_short"], "logo": m["t2_logo"]},
                  "toss": (f"{m['toss_winner_name']} won the toss and chose to {m['elected_to'].lower()}"
                           if m["toss_winner_id"] else None),
                  "mom": m["mom_name"]},
        "innings": [], "current": None, "striker": None, "non_striker": None, "bowler": None,
        "recent": [], "status_line": "",
    }
    for i in inns:
        i = get_innings_by_id(db, i["id"])
        out["innings"].append({"number": i["innings_number"], "team_id": i["batting_team_id"],
                               "short": next(x["bat_short"] for x in inns if x["id"] == i["id"]),
                               "runs": i["total_runs"], "wickets": i["wickets"],
                               "overs": fmt_overs(i["balls_bowled"]), "balls": i["balls_bowled"]})
    if not inns:
        out["status_line"] = f"Match starts {m['match_date']}" if m["status"] == "Upcoming" else ""
        return out
    cur = get_innings_by_id(db, inns[-1]["id"])
    meta = inns[-1]
    rows = innings_balls(db, cur["id"])
    pm = players_map(db, cur["batting_team_id"], cur["bowling_team_id"])
    balls_left = m["total_overs"] * 6 - cur["balls_bowled"]
    crr = economy(cur["total_runs"], cur["balls_bowled"])
    target = rrr = need = None
    if cur["innings_number"] == 2:
        target = inns[0]["total_runs"] + 1
        need = max(0, target - cur["total_runs"])
        rrr = round(need * 6.0 / balls_left, 2) if balls_left > 0 else None
    reason = innings_over_reason(db, cur) if m["status"] == "Live" else None
    # partnership since the last wicket
    p_runs = p_balls = 0
    for x in reversed(rows):
        if x["is_wicket"]:
            break
        p_runs += ball_total(x)
        p_balls += 1 if is_legal(x) else 0
    out["current"] = {
        "number": cur["innings_number"], "innings_id": cur["id"], "complete": bool(cur["is_complete"]),
        "batting_team": {"id": cur["batting_team_id"], "name": meta["bat_name"], "short": meta["bat_short"],
                         "logo": meta["bat_logo"]},
        "bowling_team": {"id": cur["bowling_team_id"], "name": meta["bowl_name"], "short": meta["bowl_short"]},
        "runs": cur["total_runs"], "wickets": cur["wickets"], "overs": fmt_overs(cur["balls_bowled"]),
        "balls": cur["balls_bowled"], "crr": crr, "target": target, "rrr": rrr, "need": need,
        "balls_left": balls_left, "over_reason": reason, "extras": cur["extras"],
        "partnership": {"runs": p_runs, "balls": p_balls},
    }
    out["striker"] = _player_brief(pm, cur["striker_id"], rows)
    out["non_striker"] = _player_brief(pm, cur["non_striker_id"], rows)
    out["bowler"] = _player_brief(pm, cur["bowler_id"], rows, bowler=True)
    for x in rows[-12:]:
        out["recent"].append({"label": ball_label(x), "kind": ball_kind(x), "runs": ball_total(x),
                              "over": f"{x['over_number']}.{x['ball_number']}"})
    if m["status"] == "Completed":
        out["status_line"] = m["result_summary"] or ""
    elif m["status"] == "Live":
        if reason:
            out["status_line"] = f"Innings break - {reason}" if cur["innings_number"] == 1 else reason
        elif cur["innings_number"] == 2:
            out["status_line"] = (f"{meta['bat_name']} need {need} run{'s' if need != 1 else ''} "
                                  f"in {balls_left} ball{'s' if balls_left != 1 else ''}")
        elif cur["is_complete"]:
            out["status_line"] = "Innings break"
        else:
            out["status_line"] = f"{meta['bat_name']} batting - CRR {crr}"
    return out


def scorer_state(db, match_id):
    """Everything the ball-by-ball scorer UI needs."""
    payload = live_payload(db, match_id)
    cur = current_innings(db, match_id)
    state = {"live": payload, "ready": False, "needs": []}
    if not cur:
        return state
    out = dismissed_ids(db, cur["id"])
    bat = [{"id": p["id"], "name": p["name"]} for p in team_players(db, cur["batting_team_id"])]
    bowl = [{"id": p["id"], "name": p["name"]} for p in team_players(db, cur["bowling_team_id"])]
    last = db.execute("SELECT bowler_id FROM balls WHERE innings_id=? ORDER BY id DESC LIMIT 1",
                      (cur["id"],)).fetchone()
    barred = last["bowler_id"] if last and cur["balls_bowled"] % 6 == 0 and cur["balls_bowled"] > 0 else None
    avail = [{"id": p["id"], "name": p["name"]} for p in available_batsmen(db, cur)]
    state.update(batting=bat, bowling=bowl, dismissed=sorted(out), available=avail,
                 barred_bowler=barred, innings_complete=bool(cur["is_complete"]),
                 striker_id=cur["striker_id"], non_striker_id=cur["non_striker_id"], bowler_id=cur["bowler_id"],
                 innings_number=cur["innings_number"],
                 commentary=[{"over": f"{b['over_number']}.{b['ball_number']}", "text": b["commentary"]}
                             for b in reversed(innings_balls(db, cur["id"])[-8:])])
    if not cur["striker_id"] or not cur["non_striker_id"]:
        state["needs"].append("batsmen")
    if not cur["bowler_id"]:
        state["needs"].append("bowler")
    state["ready"] = not state["needs"] and not cur["is_complete"]
    return state


# ----------------------------------------------------------------------------
# player profile & leaderboard
# ----------------------------------------------------------------------------
def player_detail(db, pid):
    p = db.execute("SELECT p.*, t.name AS team_name, t.short_name AS team_short, t.logo AS team_logo "
                   "FROM players p JOIN teams t ON t.id=p.team_id WHERE p.id=?", (pid,)).fetchone()
    if not p:
        return None
    bat_inns, bowl_inns = [], []
    q = ("SELECT i.id, i.match_id, m.match_date, i.batting_team_id, i.bowling_team_id, "
         "t1.short_name AS bat_short, t2.short_name AS bowl_short FROM innings i "
         "JOIN matches m ON m.id=i.match_id JOIN teams t1 ON t1.id=i.batting_team_id "
         "JOIN teams t2 ON t2.id=i.bowling_team_id WHERE i.batting_team_id IN (?) OR i.bowling_team_id IN (?) "
         "ORDER BY m.match_date, i.innings_number")
    for i in db.execute(q, (p["team_id"], p["team_id"])).fetchall():
        rows = innings_balls(db, i["id"])
        if i["batting_team_id"] == p["team_id"]:
            if any(x["striker_id"] == pid or x["non_striker_id"] == pid for x in rows):
                st = bat_stats(rows, pid)
                out = any(x["is_wicket"] and x["player_out_id"] == pid for x in rows)
                st.update(match_id=i["match_id"], opp=i["bowl_short"], out=out, date=i["match_date"])
                bat_inns.append(st)
        elif any(x["bowler_id"] == pid for x in rows):
            st = bowl_stats(rows, pid)
            st.update(match_id=i["match_id"], opp=i["bat_short"], date=i["match_date"])
            bowl_inns.append(st)
    dismissals = sum(1 for x in bat_inns if x["out"])
    best_bat = max(bat_inns, key=lambda x: (x["runs"], -x["balls"]), default=None)
    best_bowl = max(bowl_inns, key=lambda x: (x["wickets"], -x["runs"]), default=None)
    summary = {
        "innings": len(bat_inns), "not_outs": len(bat_inns) - dismissals,
        "avg": average(p["runs_scored"], dismissals), "sr": strike_rate(p["runs_scored"], p["balls_faced"]),
        "highest": (f"{best_bat['runs']}{'' if best_bat['out'] else '*'}" if best_bat else "-"),
        "fifties": sum(1 for x in bat_inns if x["runs"] >= 50),
        "overs": fmt_overs(p["balls_bowled"]), "econ": economy(p["runs_conceded"], p["balls_bowled"]),
        "bowl_avg": average(p["runs_conceded"], p["wickets_taken"]),
        "bowl_sr": average(p["balls_bowled"], p["wickets_taken"]),
        "best_bowling": (f"{best_bowl['wickets']}/{best_bowl['runs']}" if best_bowl else "-"),
        "three_w": sum(1 for x in bowl_inns if x["wickets"] >= 3),
    }
    return {"player": p, "summary": summary, "bat_inns": bat_inns, "bowl_inns": bowl_inns}


def leaderboard(db, limit=10, min_balls=10):
    base = ("SELECT p.*, t.short_name AS team_short, t.name AS team_name, t.logo AS team_logo "
            "FROM players p JOIN teams t ON t.id=p.team_id ")
    runs = db.execute(base + "WHERE p.runs_scored>0 ORDER BY p.runs_scored DESC, p.balls_faced ASC LIMIT ?",
                      (limit,)).fetchall()
    wkts = db.execute(base + "WHERE p.wickets_taken>0 ORDER BY p.wickets_taken DESC, p.runs_conceded ASC LIMIT ?",
                      (limit,)).fetchall()
    sixes = db.execute(base + "WHERE p.sixes>0 ORDER BY p.sixes DESC, p.runs_scored DESC LIMIT ?",
                       (limit,)).fetchall()
    sr = db.execute(base + "WHERE p.balls_faced>=? ORDER BY (p.runs_scored*1.0/p.balls_faced) DESC LIMIT ?",
                    (min_balls, limit)).fetchall()
    return {"runs": runs, "wickets": wkts, "sixes": sixes, "sr": sr, "min_balls": min_balls}
