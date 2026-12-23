# Monitoring and Performance

Status: draft • Last updated: 2025-09-15

This guide covers runtime observability, common bottlenecks, and resource limits for HelloZenno in development and production.

## Dashboards

- Backend API (Vercel project: hz_backend)
  - Deployment status, function logs, cold starts, and invocations
- Frontend (Vercel project: hz_frontend)
  - Build size, asset timings, errors
- Supabase
  - Project metrics (connections, query performance, egress)

## What drives Vercel usage

Checked 2026-08-30:

- **Usage is driven by function memory multiplied by how long functions run**, not by request counts
  or bytes served. To reduce it, make functions finish sooner or hold less memory. The older
  `docs/planning/250420_data_egress_issue.md` is about data egress, which was no longer the problem.
- **Look for crawlers in `hz_frontend`, not `hz_backend`.** Crawlers load frontend pages, and the
  SvelteKit server then calls `api.hellozenno.com` itself, so the backend sees no bot user agent.
- **Some dashboard pages showed made-up demo data**: the Observability "Paths" tab and Web Analytics
  listed routes we do not have, such as `/blog/1`. The "Routes" and "Bot Name" tabs were real. If you
  see routes that are not ours, ignore that page.

## Logs

- Local development
  - Backend: `logs/backend.log` (Loguru format, ~200-line truncation)
  - Frontend: `logs/frontend.log`
- Production
  - Vercel function logs via dashboard or CLI
  - Note: `vercel logs --json` can be noisy/limited; prefer dashboard for filtering

## Database performance

- Pooling
  - Use Supabase transaction pooler (port 6543) in production
  - Prefer short-lived transactions; avoid long-held connections in serverless
  - A request holds its connection from its first query until the response ends, so a slow external
    call (an LLM, say) in the middle of a request ties one up for seconds
  - `max_connections` in `backend/config.py` is per serverless instance. Raising it multiplies by the
    number of instances and can exhaust the Supabase pooler; shorten how long connections are held
    instead
- ORM
  - Peewee: index frequently-filtered columns; avoid N+1 queries by prefetching
- Egress
  - Monitor egress on Supabase and avoid transferring large JSON blobs unnecessarily
  - See planning: `docs/planning/250420_data_egress_issue.md`

## Common bottlenecks

- LLM generation timeouts (Vercel 300s limit, see backend/vercel.json)
  - Pre-warm content where possible; trigger background warming after initial loads
- Audio processing (TTS)
  - External TTS providers can have cold starts; cache audio and throttle requests
- Large sourcefile processing
  - Chunk operations and stream results; avoid single long-running requests
- Frontend bundle size
  - Keep an eye on `npm run build` output; split routes and defer heavy libs

## Resource limits

- Vercel function timeout 300s (configured in backend/vercel.json)
- Supabase free tier limits (connections, egress)
- Rate limiting where applicable on external services

## Quick checks

- Check Vercel deploys for error spikes and cold starts
- Tail `logs/backend.log` locally when reproducing backend issues
- Confirm Supabase connection counts and slow query logs for DB issues


