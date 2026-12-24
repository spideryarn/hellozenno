import { defineEnvVars } from '@sveltejs/kit/env';

// Both reach the browser, and both are inlined at build time, so a deploy has to pass them to the
// build as well as to the running server (scripts/prod/deploy_frontend.sh does).
export const variables = defineEnvVars({
	PUBLIC_SUPABASE_URL: { public: true, static: true },
	PUBLIC_SUPABASE_ANON_KEY: { public: true, static: true }
});
