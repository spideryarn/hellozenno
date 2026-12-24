# HelloZenno AI Agent Instructions

AI-powered language learning app with interactive vocabulary and audio generation.

See also:
- `README.md` - Project overview and quick start
- `docs/DOCUMENTATION_ORGANISATION.md` - Complete documentation guide
- `docs/reference/PROJECT_STRUCTURE.md` - Directory structure and data flow
- `docs/reference/IDEAS.md` - Where the app might go: a TypeScript backend, live audio coaching, a native app

**Knowledge belongs in this repo's markdown docs, never only in Claude's memory.** Write what you
learn into the doc that owns the subject, and signpost it from here if missing it would do harm.
Greg, 2026-12-23: *"I don't really want important knowledge to be in the Claude memory. I want it
to be in our markdown documents ... with appropriate links and signposts, e.g., from CLAUDE.md"*.

## Project Navigation

**Core directories**:
- `frontend/` - SvelteKit app (routes in `src/routes/`)
- `backend/` - Flask API (entry: `api/index.py`)
- `docs/` - Documentation (instructions, planning, reference)
- `scripts/` - Build and deployment scripts
- `logs/` - Application logs

## Architecture

**Stack**: SvelteKit frontend + Flask API + Supabase (PostgreSQL + Auth)

**Key files**:
- Backend entry: `backend/api/index.py`
- Frontend routes: `frontend/src/routes/`
- Database models: `backend/db_models.py`
- Migrations: `backend/migrations/`

**Essential docs**:
- Architecture: `docs/reference/ARCHITECTURE.md`, `frontend/docs/FRONTEND_SVELTEKIT_ARCHITECTURE.md`
- Database: `backend/docs/DATABASE.md`, `backend/docs/MODELS.md`
- Auth: `frontend/docs/AUTHENTICATION_AUTHORISATION.md`
- API: `frontend/docs/BACKEND_FLASK_API_INTEGRATION.md`
- AI models (which, where they are set, upgrading before one retires): `docs/reference/AI_MODELS.md`

## Coding Principles

See `docs/instructions/CODING-PRINCIPLES.md` for full principles.

Key points:
- Keep changes minimal and focused
- Fix root causes, not symptoms
- Start simple, add complexity later
- Raise errors early (avoid try/except wrapping)
- Comment sparingly
- Use lowercase type hints (`list[str]` not `List[str]`)

## Key Development Info

### Authentication
- Supabase JWT tokens
- Backend decorators: `@api_auth_required`, `@api_auth_optional`
- See: `frontend/docs/AUTHENTICATION_AUTHORISATION.md`

### Environment
- `.env.local` (development)
- `.env.testing` (test)
- `.env.prod` (production)

### Database
- PostgreSQL via Supabase
- Peewee ORM
- Migrations: `./scripts/local/migrate.sh`
- See: `backend/docs/MIGRATIONS.md`

### Logging
- Backend: `/logs/backend.log` (Loguru)
- Frontend: `/logs/frontend.log`
- Usage: `from loguru import logger`

### Frontend
- **Styling**: Bootstrap dark theme, `--hz-color-*` variables
- **Components**: Enhanced text, DataGrid, Cards
- **API**: Type-safe with generated routes
- **Root-relative `/api/...` URLs work in dev and 404 in production.** Pass any path the API
  returns through `resolveApiPath()` before giving it to the browser. See
  `frontend/docs/BACKEND_FLASK_API_INTEGRATION.md`, "Root-relative /api URLs"
- See: `frontend/docs/VISUAL_DESIGN_STYLING.md`, `frontend/docs/ENHANCED_TEXT.md`

### Testing
- Backend: `pytest backend/tests/`, from the repo root
- **Only one pytest run at a time.** Every session shares the `hellozenno_test` database, and two
  runs at once give random failures in both. Check `ps aux | grep pytest` first. See
  `backend/docs/BACKEND_TESTING.md`, "One run at a time"
- See: `docs/reference/TESTING.md`, `backend/docs/BACKEND_TESTING.md`
- Local test user credentials: `docs/reference/LOCAL_TEST_USERS.md`
- Dummy Greek learner: `greek@hellozenno.com` / `hello123`. Signed up through the app's
  own form, so unlike the two users above it is not in the seed SQL - it exists only in
  the local Supabase of the box where it was created (2026-09-04: the Hetzner box).

### Type Checking & Linting
Config lives in the root `pyproject.toml` (`[tool.ruff]`, `[tool.black]`), so run these
from the repo root and they pick it up automatically. `gjdutils/` is excluded from both.

```bash
source /Users/greg/.venvs/hellozenno__backend/bin/activate
ruff check .                       # lint (pass `--fix` to auto-fix)
ruff check --select E9,F63,F7,F82 .  # fatal-only subset; this one is CLEAN, keep it that way
black .                            # format (`black --check --diff .` to preview)
cd frontend && npm run check       # svelte-check; CLEAN, keep it that way
cd frontend && npm run lint        # prettier --check + eslint (`npm run format` to fix)
```

Known baseline (don't be alarmed, and please don't "fix" it in an unrelated PR):
- `ruff check .` reports ~261 findings, mostly unused imports/variables.
- `black --check .` wants to reformat ~84 files (was ~52 under black 25.1.0).
- `npm run lint` fails on ~193 prettier formatting diffs, so eslint never gets to run.
  `npx eslint .` on its own reports ~601 errors.

CI (`.github/workflows/lint-and-typecheck.yml`) runs all of these, the backend and
frontend tests, and the production build. The fatal ruff subset, `npm run check`, the tests and the build
block a PR; the rest are advisory until the backlog is
cleared. If you clear one, flip its `continue-on-error` off in the same commit.

### Frontend dependencies
- **Node 22.17+ or 24** (`engines` in `frontend/package.json`, enforced by `engine-strict`). Vercel picks
  its build and runtime version from the same line. CI uses 24.
- Avoid releases less than a week old unless they fix something urgent:
  `npm update --before=$(date -v-7d +%F)` (on Linux `date -d '7 days ago' +%F`).
- Prefer upgrading a parent package to adding an `overrides` entry. There are two: `cookie` under
  `@sveltejs/kit`, because SvelteKit 2 asks for 0.6 (0.7 checks
  names, values, domains and paths more strictly; the built server uses the 1.x copy from `@supabase/ssr`), and `tar` under
  `@mapbox/node-pre-gyp`, because no release of node-pre-gyp accepts a patched tar yet. It arrives with
  adapter-vercel, which never touches tar. `node-pre-gyp install` itself does **not** work with tar 8, so
  drop the override if you ever add a native module that installs that way. It fails loudly.
- After upgrading SvelteKit, Vite or `@supabase/ssr`, run `npm run test:unit -- --run`: see
  `frontend/docs/FRONTEND_TESTING.md`.

### Debugging
- Logs: `/logs/backend.log`, `/logs/frontend.log`
- Production (Vercel) runtime logs: `timeout 30 vercel logs https://api.hellozenno.com`
  (or `https://www.hellozenno.com`). The `timeout` matters - it live-tails and never exits.
- See: `backend/docs/DEBUGGING.md`

### Git Workflow
- Several agent sessions may share one checkout, so the branch, HEAD and staged files can change
  while you work. Re-run `git status -sb` and `git log --oneline -3` immediately before you commit.
  Don't switch branches in a shared checkout: it switches for everyone.
- Atomic commits: `git reset HEAD unwanted && git add wanted && git commit -m "type: message"`
- See: `gjdutils/docs/instructions/GIT_COMMIT_CHANGES.md`

### AI Development Modes
- See `docs/instructions/` for special modes
- See `docs/generic/CHIEF_ENGINEER.md` for complex multi-phase workflow

### Codex CLI as a subagent
For a cross-family (GPT) review or a delegated editing task, drive Codex via the wrapper —
never bare `codex exec`, which wedges on stdin and floods your context:
```bash
node scripts/run-codex.ts --model gpt-5.6-sol --effort high --prompt-file <task> --output <answer>
```
Read-only by default; `--sandbox workspace-write` to let it edit (commit or stash first). Always
check the answer file is non-empty — exit 0 with no answer is a failure that looks like agreement.
See `docs/reusable/codex-cli-as-subagent.md`.

### Triple Review
When asked to "use triple-review", invoke ALL THREE reviewers in parallel:
- `@reviewer-gpt5.2-high` - Primary reviewer (thorough, high reasoning)
- `@reviewer-gemini` - Secondary reviewer (alternative perspective)
- `@reviewer-opus` - Deep reviewer (nuanced analysis)

Proceed if all reviewers >= 80% confidence; refine if any < 80%.

## Common Commands

```bash
# Development (user has these running)
source .env.local
supabase start                     # requires Docker Desktop
export FLASK_PORT=3000
./scripts/local/run_backend.sh     # Flask on :3000
./scripts/local/run_frontend.sh    # SvelteKit on :5173
open -a "Google Chrome" http://localhost:5173

# Type checking
cd frontend && npm run check

# Database
./scripts/local/migrate.sh         # Run migrations
./scripts/local/migrations_list.sh # Check status

# Production
source /Users/greg/.venvs/hellozenno__backend/bin/activate
./scripts/prod/deploy.sh           # Deploy (see backend/docs/DEVOPS.md)
./scripts/prod/backup_db.sh        # Backup DB
```

Tip:
- If port 5173 is in use, find out who holds it first with `lsof -nP -iTCP:5173 -sTCP:LISTEN` - on Greg's shared remote box it is probably another project's dev server, and killing it destroys somebody else's work. Run on 5174 instead: `cd frontend && npm run dev -- --port 5174 --strictPort` (Vite ignores a `PORT` variable), with `VITE_FRONTEND_URL=http://localhost:5174` in `.env.local` so the API accepts calls from it. The full recipe for that box is in `backend/docs/DEVOPS.md`, "Running on the shared Hetzner box".

- Flask backend should auto-reload on Python changes in development, but it can occasionally get stuck. If changes don't show up, restart `./scripts/local/run_backend.sh`.
