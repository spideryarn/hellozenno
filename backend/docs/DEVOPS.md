# Infrastructure & Development Guide

This document provides an overview of the infrastructure, deployment processes, and development workflows for the Hello Zenno application.

## Architecture Overview

Hello Zenno uses a dual-architecture approach:

1. **Flask API Backend** - Located in `backend/api/index.py` and `backend/views/*_api.py`, deployed to `api.hellozenno.com`
2. **SvelteKit Frontend** - Located in `frontend/`, deployed to `www.hellozenno.com`

For more detailed information on the architecture:
- [SvelteKit Architecture](../../frontend/docs/FRONTEND_SVELTEKIT_ARCHITECTURE.md)
- [Flask API Integration](../../frontend/docs/BACKEND_FLASK_API_INTEGRATION.md)
- [Vercel Setup Plan](../../docs/planning/250331_Vercel_setup_for_SvelteKit.md)
- See also: [Database Documentation](../../docs/DATABASE.md) and [Migrations Guide](../../docs/MIGRATIONS.md)
- `frontend/docs/AUTHENTICATION_AUTHORISATION.md`


## Common Operations

### Local Development

#### Running the Backend
```bash
export FLASK_PORT=3000  # Required environment variable
./scripts/local/run_backend.sh
```

The Flask API runs on port 3000 and generates logs in `logs/backend.log`.

#### Running the Frontend
```bash
./scripts/local/run_frontend.sh
```

The SvelteKit frontend runs on port 5173 and generates logs in `logs/frontend.log`.

#### Running on the shared Hetzner box

`gjd-remote setup` installs dependencies only. For what the box is and how the repo got there, see
[the box setup plan](../../docs/plans/260831a_remote_box_gjd_remote_setup.md). To run the app there:

1. **Complete `.env.local`.** `gjd-remote push-env` leaves out `DATABASE_URL` and `FLASK_SECRET_KEY`.
   Use `postgresql://postgres:postgres@127.0.0.1:54322/postgres` and any random string. Also check
   `PUBLIC_SUPABASE_ANON_KEY`: it once arrived as a row of asterisks, which shows up as SvelteKit 500s
   saying "Expected 3 parts in JWT; got 1". The local value is the `ANON_KEY` that
   `supabase status -o env` prints.
2. **Run the frontend on 5180.** Port 5173 belongs to another repo there. Set
   `VITE_FRONTEND_URL=http://localhost:5180` in `.env.local`, or the API refuses the browser's calls
   (CORS).

```bash
# In each terminal, from the repo root. `set -a` matters: a plain `source .env.local`
# does not export the values, so SvelteKit never sees them.
source .venv/bin/activate && set -a && . ./.env.local && set +a

FLASK_PORT=3000 ./scripts/local/run_backend.sh                # terminal 1
cd frontend && npm run dev -- --port 5180 --strictPort        # terminal 2
```

`run_frontend.sh` always uses Vite's default port, so don't use it there. Without `--strictPort`,
Vite quietly moves to the next free port, which may be one another project expects to use.

The box has no `psql`. To create the [local test users](../../docs/reference/LOCAL_TEST_USERS.md):

```bash
docker exec -i supabase_db_hellozenno psql -U postgres -d postgres < backend/oneoff/create_local_test_auth_users.sql
```

### Dependency Management

#### Svelte 5 Compatibility

The application uses Svelte 5. All dependencies have been updated or replaced with custom components to ensure full compatibility with Svelte 5.

### Testing
```bash
pytest  # Run all tests
pytest test_file.py  # Single file
pytest -k test_name  # Single test
```

### Deployment

The project uses Vercel for deployment with separate projects for backend and frontend.

#### Prerequisites
The deployment script requires a Python virtual environment with backend dependencies:
```bash
# Activate virtual environment (e.g., /Users/greg/.venvs/hellozenno__backend)
source /path/to/venv/bin/activate
pip install -r backend/requirements.txt
```

`deploy.sh` first runs `check_ready.sh`, which stops before anything changes if the virtualenv's
versions are wrong, or if `.env.prod`, `.env.local` or either `.vercel/project.json` is missing. All
of those are gitignored, so copy them into a new worktree. Without `project.json`, the Vercel CLI
would offer to create a new project. Last, it builds the frontend, and opens a text and a sentence
from the result under the stricter rules that Vercel's Node has. This takes a minute or two.

It then runs `check_paid_services.py`, which makes one small request per voice to ElevenLabs, and
one each to OpenAI and Claude, with production's keys. It names any voice that has gone. This costs
about 2.5 cents. If one of the services is down and you need to deploy an urgent fix, add `--skip-paid-check`.

For a worked example, with rollback, see
[the December 2026 runbook](../../docs/plans/261224a_release_runbook.md).

#### Full Deployment
```bash
./scripts/prod/release.sh  # deploy.sh, then check the live site, and print how to roll back
./scripts/prod/deploy.sh  # Deploy both backend and frontend to production
./scripts/prod/deploy.sh --preview  # Deploy to preview environments
```

#### Component Deployment
```bash
./scripts/prod/deploy_backend.sh  # Deploy only the backend
./scripts/prod/deploy_frontend.sh  # Deploy only the frontend
./scripts/prod/release.sh --frontend-only  # The same, with the checks before and after
```

Each part is deployed with `--skip-domain`, then given the live address with `vercel promote`. After a
rollback, nothing goes live without that. The address of a single deployment needs a Vercel login, so
the scripts can't check its pages before it is live. Instead, `npm run build` ends by opening a text and
a sentence, so a build that can't do that fails on Vercel, and never goes live.
Once a part is live, the scripts check it at once. If the frontend keeps failing, they put the version from
before back. If the API does, they stop, because old code may not suit a database that was just migrated.

Each deployment script includes health checks to verify successful deployment. Then check the live
site properly, in about a minute, reading only: `python3 scripts/prod/check_live_site.py`

#### Backup
```bash
./scripts/prod/backup_db.sh             # to backup/, or $BACKUP_DIR
./scripts/prod/check_backup.sh <file>   # restores it into a throwaway local Postgres, and compares row counts
```

`backup_db.sh` uses Supabase's port 5432 rather than the app's 6543. Port 6543 shares each connection
between users, so `pg_dump`'s settings could be lost, or left behind for the live app.

The deploy scripts pass every `.env.prod` value to `vercel` on the command line, where other programs
on the same machine can see them while it runs.

Note that neither Vercel project is connected to a git repository, so there is no
auto-deploy on push - nothing reaches production until someone runs these scripts.
Environment variables are read from `.env.prod` and injected per-deploy via the
Vercel CLI, so changing `.env.prod` also requires a redeploy to take effect.

#### Changing gjdutils (IMPORTANT)

`gjdutils` is installed from two different places, and it is easy to fix
something locally and deploy a build that still has the bug:

- **Locally** it is an editable install pointing at the `gjdutils/` submodule, so
  edits take effect immediately.
- **In production** the submodule never ships (it sits outside `backend/`, which
  is the deployment root). `backend/requirements.txt` installs gjdutils **from
  PyPI**.

So a fix in the submodule does not reach production on its own. After changing
gjdutils you must publish it and bump the pin:

```bash
# in the gjdutils submodule
# 1. bump the version in src/gjdutils/__version__.py
# 2. commit and push (the release flow requires a clean working tree)
gjdutils pypi deploy all

# back in hellozenno
# 3. raise the floor in backend/requirements.txt, e.g. gjdutils>=0.6.2
# 4. deploy as usual
./scripts/prod/deploy_backend.sh
```

Keep the version pinned rather than bare. An unpinned `gjdutils` means any
redeploy silently picks up whatever is on PyPI at that moment.

### Database Setup

```bash
./scripts/local/init_db.sh  # Set up local PostgreSQL database
```

### Database Migrations

- Create: `python utils/migrate.py create migration_name`
- Run locally: `./scripts/local/migrate.sh`
- List migrations: `./scripts/local/migrations_list.sh`
- Production: Handled by deploy.sh via `./scripts/prod/migrate.sh`

## Resource Management

### Vercel Resources

#### Frontend Project
Managed through Vercel dashboard (`hz_frontend` project):
- Serverless function configuration
- Environment variables
- Deployment settings
- Monitoring and logs

#### Backend API Project
Managed through Vercel dashboard (`hz_backend` project):
- Serverless function configuration
- Environment variables
- Deployment settings
- Monitoring and logs

### Database Resources
Managed through Supabase dashboard:
- Connection pooling
- Compute resources
- Storage
- Backups
- Monitoring

## Environment Configuration

### Local Development

1. Copy `.env.example` to `.env.local` and fill in your credentials
2. Install development requirements: `pip install -r requirements-dev.txt`
3. Make scripts executable: `chmod +x scripts/**/*.sh`
4. Set up local database: `./scripts/local/init_db.sh`
5. Install frontend dependencies: `cd frontend && npm install`

### Production Configuration

- Backend: Environment variables are set in `.env.prod` and deployed to Vercel
- Frontend: Environment variables including `VITE_API_URL` are set in `.env.prod` and deployed to Vercel

### Database Access

- Production database (Supabase):
  - Direct connection using DATABASE_URL from .env.prod
  - Uses transaction pooling on port 6543
  - Monitor via Supabase dashboard
  - Automatic backups handled by Supabase

For local development with production database:
- Use `.env.prod` which contains the production database credentials
- Set environment variable: `export USE_LOCAL_TO_PROD=1`
- Your script can now use utils/db_connection.py to connect to production
- Remember to unset when done: `unset USE_LOCAL_TO_PROD`

## Monitoring and Logging

### Monitoring
- Frontend: Monitor via Vercel dashboard for `hz_frontend` project
- Backend API: Monitor via Vercel dashboard for `hz_backend` project
- Database: Monitor via Supabase dashboard

### Logging
- Flask API logs: `logs/backend.log` (limited to 200 lines)
- SvelteKit dev server logs: `logs/frontend.log`
- Production logs: see DEBUGGING.md for the issues with `vercel logs --json`

## API Integration

The Flask API automatically generates TypeScript type definitions for all routes:
- Route definitions are stored in `frontend/src/lib/generated/routes.ts`
- SvelteKit components use these definitions for type-safe API calls

For more details on API integration, see [Flask API Integration](../../frontend/docs/BACKEND_FLASK_API_INTEGRATION.md). 