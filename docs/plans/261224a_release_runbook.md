# Release runbook

See also: `backend/docs/DEVOPS.md` (how deploys work), `backend/docs/MIGRATIONS.md`, `docs/reference/AUDIO.md`.

## What the next release has

Production runs commit `5fec5ed`, deployed on 24 December 2026. The next release is everything merged to `main` since then, and migration 050, which limits what can be read straight from the database.

**Not included:** #4 (SvelteKit 3) and #7 (drops columns that still hold data; its migration is numbered 049, which is taken, so it needs renumbering).

## Before

Everything here can be run by anyone with the production files. None of it uses the `vercel` command.

1. Merge everything that is going out, and test the result.
2. Make a clean checkout. The usual one may hold unfinished work, and its virtualenv is too old.

   ```bash
   cd ~/dev/hellozenno && git fetch origin
   git worktree add --detach ~/dev/hellozenno-release origin/main
   cp .env.prod .env.local ~/dev/hellozenno-release/
   for p in backend frontend; do
     mkdir -p ~/dev/hellozenno-release/$p/.vercel
     cp $p/.vercel/project.json ~/dev/hellozenno-release/$p/.vercel/
   done
   cd ~/dev/hellozenno-release
   python3.12 -m venv .venv && source .venv/bin/activate
   python -m pip install -r backend/requirements.txt
   ./scripts/prod/check_ready.sh
   ```

3. Check that ElevenLabs, OpenAI and Claude work with production's keys. It costs about 2.5 cents, and prints that first. `deploy.sh` runs it again, but it is better to find a problem now.

   ```bash
   python scripts/prod/check_paid_services.py
   ```

   It must end "All the paid services work".
4. Back up the database, then test the backup by restoring it into a throwaway local Postgres. Check `pg_dump --version` says 15 or later first, as an older one refuses production's Postgres 15:

   ```bash
   BACKUP_DIR=~/dev/hellozenno/backup ./scripts/prod/backup_db.sh
   ./scripts/prod/check_backup.sh ~/dev/hellozenno/backup/<the file it names>
   ```

   It must end "Every row of every table was restored". The file holds readers' data: keep it out of git and shared folders.
5. See which migrations will run. This only reads. It must list 050 and nothing else:

   ```bash
   ./scripts/prod/migrate.sh --dry-run
   ```

## Deploy

It needs `vercel login` to have been done on this machine, by someone who can deploy both projects. It works from any folder, turns on the checkout's `.venv`, and never waits for an answer:

```bash
BACKUP_DIR=~/dev/hellozenno/backup ~/dev/hellozenno-release/scripts/prod/release.sh
```

1. It checks the checkout, and that Vercel is logged in, and records the two live deployments.
2. It runs `deploy.sh`, which checks the paid services, runs migration 050, checks that the website can still read its tables, writes the sitemaps, deploys the API and checks its health, then deploys the frontend. Before any of that, it builds the frontend and opens a text and a sentence as Vercel would. Vercel's own build does so too. Each part is built first, and only then given the live address. Then it is checked at once: the API's health, or the site's pages, including a text, a sentence and the lists. If the frontend keeps failing, the version from before is put back, unless the fault is only the API's or someone has made another version live. The API is never put back by itself, because that would run old code on a database that has just been migrated: the release stops, and a person decides. It stops at the first failure.
3. It checks the live site. This reads only, and costs nothing.
4. However it ends, it prints the commands to roll back, and which parts are new.

All its output is also saved in `BACKUP_DIR`. Run it somewhere that won't stop it after a time limit: allow at least 30 minutes. Don't run anything else against production meanwhile.

**To deploy only the frontend,** add `--frontend-only`. The API and the database stay as they are.

**What readers may notice:** very little. Vercel switches to each new version once it is built. For the few minutes between the API and the frontend, the old pages use the new API, which they can. A tab left open from before may reload in full at the next click.

With `--frontend-only`, the API is the same as before, whatever the table says.

| If it stops at | What has changed | What to do |
| --- | --- | --- |
| "Not ready to deploy", or "Couldn't look up the deployment" | Nothing | Fix what it says, run it again |
| The check of the paid services | Nothing | Fix the one it names. For an urgent fix while a service is down, add `--skip-paid-check` |
| The migration | Nothing: it is all or nothing. It gives up after 5 seconds if the tables are busy | If they were busy, run it again |
| "The website can't read" | The migration. The site's lists may be empty now | Open the live list of what it names (for `sourcedir`, the sources), then the other four, logged out. If any is empty or fails, undo it at once: see Rollback, below. If all five show rows, leave it: the fault is this machine's connection or the public key in `.env.prod` |
| The sitemaps, or the API deploy | The migration only. The live API and site work with it | Fix, run it again |
| "doesn't work. Putting ... back" | The frontend is the old one again, if it says so. The API is new | Fix, then run it again with `--frontend-only` |
| "It is STILL LIVE" at the API's address | The API is new and not healthy, the frontend is old | Look at its logs in Vercel now. Either fix it, or put the old one back with the command it printed, after checking that the old code works with the migrations that ran |
| "It is STILL LIVE" at the site's address | Both are new, but the API didn't answer as it should, so the pages couldn't all be checked | Look at the API first. Roll back with the commands it printed if needed. If you were finishing a release with `--frontend-only`, the command for the API is in the first run's log |
| The frontend deploy | The API is new, the frontend is old. They work together | Fix, then run the same command with `--frontend-only` |
| "was built, but is not live" | That part is still the old one, unless Vercel was only slow | Look at what is live, with the commands below. If it is still the old one, run `vercel promote <the ID it gave> --scope <orgId>` in that part's folder. Confirm the ID with `vercel inspect`, then check it at once, as the script hasn't: `./scripts/prod/check_health.sh` for the API, `python3 scripts/prod/check_live_site.py --pages-only` for the frontend. Roll back if that fails. If the second one exits with 3 (`echo $?`), only the API failed: leave the frontend, and look at the API |
| "is live ... and works, but Vercel reported a problem" | That part is new, and passed its check. Vercel may only have been slow, or may not have moved every address | Look at the project's domains in Vercel. If all are right, go on: if this was the API, run the same command with `--frontend-only` |

**If it is cut off part way,** the site still works: each step leaves a working mix of old and new. The end of the log shows the step it had reached. A Vercel build that had started can still finish and go live, so wait a few minutes, then see what is live with the two commands below, adding `--scope <orgId in .vercel/project.json>` if Vercel can't find them. Then run `release.sh` again. If neither part has changed, it starts afresh, and every step is safe to repeat. If only the API has, it changes nothing, and tells you to add `--frontend-only`. If the first run is still going, it says so. After a fix it is a new commit and a new record, so for a rollback use the `live_before_<commit>.txt` in `BACKUP_DIR` from this release's first try: it has the API's deployment, then the frontend's.

```bash
(cd backend && vercel inspect https://api.hellozenno.com)
(cd frontend && vercel inspect https://www.hellozenno.com)
```

On Vercel's free plan you can only roll back to the deployment just before the live one, so don't deploy twice over a problem: roll back first.

If Vercel refuses because of the commit's author, that is because GitHub makes the merge commits. Ask Greg to check that their Vercel account is linked to their GitHub one.

## After

1. `release.sh` has already run the quick checks. To run them again: `python3 scripts/prod/check_live_site.py`

2. Check these, in a browser, logged in:

   - [ ] The lists of sources, lemmas, wordforms, sentences and phrases all show rows, logged in and logged out. The script sees only the first HTML, logged out
   - [ ] Still logged in from before the deploy, or can log in, and return to the page you were on
   - [ ] "My Language" is in the profile menu
   - [ ] Open a text, and hover over a word
   - [ ] Press the speaker on a word that has no audio: it plays. Reload and press again: it plays at once
   - [ ] Do that with a Greek word: the voice sounds Greek. An AI judged the 23 Greek voices, and no native speaker has heard them yet. To go back to the old ones, run `git revert -m 1 8a7e8fa`, which puts the tests and checks back too, and release that
   - [ ] As an ordinary user, the delete button shows on a word you added and not on somebody else's. As an admin, it shows on both. Don't press it
   - [ ] Import a web page: the paragraphs look right
   - [ ] Import `http://127.0.0.1/`: refused, "not on the public internet"
   - [ ] Upload a short Greek MP3: its text appears
   - [ ] `/admin` opens for an admin
   - [ ] Still logged in after more than an hour
   - [ ] Log out: the page shows you as logged out, and stays so after a reload

3. Look at both projects' logs in Vercel for new errors, now and the next day.
4. Remove the clean checkout, which holds production's secrets: `git worktree remove --force ~/dev/hellozenno-release`. Wait until you are sure you won't roll back.

## Rollback

Each part can be rolled back alone. Before rolling back the API, check that the old code works with the migrations that ran. It works with 050, which changes nothing for the API.

**Frontend or API:** use the commands that `release.sh` printed. They are also at the end of its log. Vercel may ask you to confirm; `--yes` answers that.

It takes seconds, and needs no build. **Afterwards, Vercel stops putting new deployments live by itself.** The deploy scripts allow for that. After any other deploy, run `vercel promote <new deployment>` in that folder.

The frontend from before this release fails the script's list checks, as it only showed the rows once its JavaScript had started.

**Migration 050:** this undoes the last migration that ran, so check first, with `migrate.sh --dry-run`, that it says there is nothing to run. It turns row-level security off for the five tables that the website reads, and leaves the rest closed. From the clean checkout, with its `.venv` on:

```bash
./scripts/prod/migrate.sh --undo-last && ./scripts/prod/check_direct_reads.sh
```

The next full deploy would run it again, so fix it first.

**The backup** is the last resort: restoring it loses everything readers have done since. Nothing in this release should need it. Ask Greg first.
