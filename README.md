# Credora automated CPV platform

The approved plan is in [docs/PLAN.md](docs/PLAN.md). The design it follows is in `design/`.

**Progress:** step 1 of 16 (skeleton, Docker, database, tests, sidebar). There is no sign-in yet, so do not put this online.

## Start it

Needs Docker Desktop and Python.

1. First time only: `python scripts/create_env.py` creates `.env` with random passwords.
2. `docker compose up -d --build --wait`
3. Open http://localhost:8090. Add `?view=user` to see a normal user's menu.

Stop it with `docker compose stop`. Your data is kept.

## Test it

- Backend: `docker compose -f docker-compose.test.yml up --build --exit-code-from tests`
- Frontend: `npm test` inside `frontend/` (also runs when the web image is built)

## Containers

| Name | Purpose |
|---|---|
| `web` | Screens; forwards `/api` and `/health` to the API. The only one reachable from outside Docker |
| `api` | FastAPI |
| `worker` | Background jobs |
| `postgres` | Database |
| `migrate` | Updates the database structure at start, then exits. "Exited (0)" is normal |

`/health` returns `ok`, `degraded` (worker stopped) or `down` with status 503 (database unreachable).

## Good to know

- `DB_OWNER_PASSWORD` is set when the database is first created. Changing it in `.env` later does not change it in the database. `DB_APP_PASSWORD` can be changed: edit `.env` and start again.
- Colours and sizes come from `design/ds/credora/tokens.json`. After changing that file, run `npm run tokens` in `frontend/`.
