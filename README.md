# Local Cricket Tournament Manager

Flask + SQLite + Tailwind (CDN) + vanilla JS. Public live scores, points table with NRR, player stats, and an admin ball-by-ball scorer.

## Run
    pip install -r requirements.txt
    python app.py            # http://localhost:5000

The app starts with an empty database. Add teams, players and matches from the admin panel.
Admin: http://localhost:5000/admin/login - password `admin123` by default; set `ADMIN_PASSWORD` (and optionally `SECRET_KEY`, `PORT`).

## Scoring conventions
- Wide: runs = extra runs run; 1 penalty run is added automatically. No-ball: runs = bat runs; +1 penalty.
- Strike rotates on odd runs and at the end of each over; the over's bowler must be re-selected (not the same bowler twice in a row).
- Wicket: choose dismissal, who is out (run-outs), optional fielder, runs completed, next batsman.
- Finish Match: winner, +2 (win) / +1 (tie) points and NRR are recalculated from all completed matches. All-out sides are charged their full quota of overs for NRR.
- Uploads: png/jpg/jpeg/webp, max 4 MB, stored in static/uploads/{teams,players,tournament}.
