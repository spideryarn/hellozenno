/**
 * Runs the real SvelteKit server (through Vite, with our vite config) against a stub that plays
 * both Supabase Auth and the Flask API, and makes real HTTP requests to it.
 *
 * It covers what a SvelteKit, @supabase/ssr, devalue or sanitize-html upgrade could break without
 * a type error: reading and refreshing the auth cookies, the server load functions, how their data
 * is serialized into the page, redirects, and error pages. Nothing here leaves this machine.
 */
// @ts-expect-error jsdom has no types of its own, and @types/jsdom 27 needs a vulnerable parse5
import { JSDOM } from 'jsdom';
import { createServer as createHttpServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { createServer as createViteServer, type ViteDevServer } from 'vite';

type StubRequest = { method: string; path: string; authorization?: string };
type StubResponse = { status: number; body: unknown };

const COOKIE = 'sb-127-auth-token'; // @supabase/ssr names it after the first label of the host
const USER = {
	id: '11111111-1111-4111-8111-111111111111',
	aud: 'authenticated',
	role: 'authenticated',
	email: 'reader@example.test',
	app_metadata: {},
	user_metadata: {},
	created_at: '2026-01-01T00:00:00Z'
};

let stub: Server;
let vite: ViteDevServer;
let origin: string;
let requests: StubRequest[] = [];
let answers: Record<string, StubResponse> = {};

function jwt(expiresAt: number, label: string): string {
	const part = (value: object) => Buffer.from(JSON.stringify(value)).toString('base64url');
	return `${part({ alg: 'HS256', typ: 'JWT' })}.${part({ sub: USER.id, exp: expiresAt, label })}.c2ln`;
}

function makeSession(secondsLeft: number, label: string) {
	const expires_at = Math.floor(Date.now() / 1000) + secondsLeft;
	return {
		access_token: jwt(expires_at, label),
		refresh_token: `refresh-${label}`,
		token_type: 'bearer',
		expires_in: secondsLeft,
		expires_at,
		user: USER
	};
}

const cookieHeader = (session: object) =>
	`${COOKIE}=base64-${Buffer.from(JSON.stringify(session)).toString('base64url')}`;

const get = (path: string, headers: Record<string, string> = {}) =>
	fetch(`${origin}${path}`, { headers, redirect: 'manual' });

beforeAll(async () => {
	stub = createHttpServer((req, res) => {
		const path = new URL(req.url!, 'http://stub').pathname;
		requests.push({ method: req.method!, path, authorization: req.headers.authorization });
		const answer = answers[`${req.method} ${path}`] ?? { status: 404, body: {} };
		res.writeHead(answer.status, {
			'content-type': 'application/json',
			// As Supabase Auth does. Without it, auth-js ignores the `code` of an error
			'x-supabase-api-version': '2024-01-01'
		});
		res.end(JSON.stringify(answer.body));
	});
	await new Promise<void>((resolve) => stub.listen(0, '127.0.0.1', resolve));
	const stubUrl = `http://127.0.0.1:${(stub.address() as AddressInfo).port}`;

	// process.env wins over any .env file, so a developer's own settings are never used
	vi.stubEnv('PUBLIC_SUPABASE_URL', stubUrl);
	vi.stubEnv('PUBLIC_SUPABASE_ANON_KEY', 'test-anon-key');
	vi.stubEnv('VITE_API_URL', stubUrl);

	vite = await createViteServer({
		logLevel: 'error',
		server: { host: '127.0.0.1', port: 0, hmr: false, watch: null }
	});
	await vite.listen();
	origin = `http://127.0.0.1:${(vite.httpServer!.address() as AddressInfo).port}`;
}, 60_000);

afterAll(async () => {
	await vite?.close();
	await new Promise((resolve) => (stub ? stub.close(resolve) : resolve(undefined)));
	vi.unstubAllEnvs();
});

beforeEach(() => {
	requests = [];
	answers = {
		'GET /auth/v1/user': { status: 200, body: USER },
		'GET /api/profile/current': { status: 200, body: { success: true, profile: {} } },
		'GET /api/admin/whoami': { status: 200, body: { is_admin: false } }
	};
});

describe('auth cookies', { timeout: 60_000 }, () => {
	it('serves an anonymous reader without contacting Supabase or setting a cookie', async () => {
		const response = await get('/about');
		const html = await response.text();

		expect(response.status).toBe(200);
		expect(html).toContain('Login / Sign Up');
		expect(response.headers.getSetCookie()).toEqual([]);
		expect(requests).toEqual([]);
	});

	it('reads the session cookie, checks it with Supabase and forwards the token to the API', async () => {
		const session = makeSession(3600, 'valid');
		const response = await get('/about', { cookie: cookieHeader(session) });
		const html = await response.text();

		expect(response.status).toBe(200);
		expect(html).toContain(USER.email);
		expect(html).not.toContain('Login / Sign Up');
		const bearer = `Bearer ${session.access_token}`;
		expect(requests).toContainEqual({
			method: 'GET',
			path: '/auth/v1/user',
			authorization: bearer
		});
		expect(requests).toContainEqual({
			method: 'GET',
			path: '/api/admin/whoami',
			authorization: bearer
		});
	});

	it('treats a session that Supabase rejects as anonymous', async () => {
		answers['GET /auth/v1/user'] = {
			status: 403,
			body: { code: 'bad_jwt', message: 'invalid JWT' }
		};
		const session = makeSession(3600, 'forged');
		const response = await get('/about', { cookie: cookieHeader(session) });
		const html = await response.text();

		expect(response.status).toBe(200);
		expect(html).toContain('Login / Sign Up');
		expect(html).not.toContain(USER.email);
		expect(html).not.toContain(session.access_token);
		expect(requests.map((r) => r.path)).not.toContain('/api/admin/whoami');
	});

	it('signs the reader out when a refreshed session turns out to be revoked', async () => {
		const fresh = makeSession(3600, 'fresh');
		answers['POST /auth/v1/token'] = { status: 200, body: fresh };
		answers['GET /auth/v1/user'] = {
			status: 403,
			body: { code: 'session_not_found', message: 'Session from session_id claim does not exist' }
		};
		const response = await get('/about', { cookie: cookieHeader(makeSession(-60, 'expired')) });

		expect(response.status).toBe(200);
		expect(await response.text()).toContain('Login / Sign Up');
		expect(requests.map((r) => r.path)).toEqual(['/auth/v1/token', '/auth/v1/user']);
		expect(requests[1]!.authorization).toBe(`Bearer ${fresh.access_token}`);
		const cookies = response.headers.getSetCookie().filter((c) => c.startsWith(`${COOKIE}=`));
		expect(cookies).toHaveLength(1);
		expect(cookies[0]).toMatch(new RegExp(`^${COOKIE}=;.*Max-Age=0`));
		expect(response.headers.get('cache-control')).toContain('no-store');
	});

	it('refreshes an expired session and sends the new one back as a site-wide cookie', async () => {
		const fresh = makeSession(3600, 'fresh');
		answers['POST /auth/v1/token'] = { status: 200, body: fresh };
		const response = await get('/languages', {
			cookie: cookieHeader(makeSession(-60, 'expired'))
		});
		expect(await response.text()).toContain(USER.email);

		const cookies = response.headers.getSetCookie();
		const sent = cookies.find((c) => c.startsWith(`${COOKIE}=base64-`));
		expect(sent).toMatch(/; Path=\/(;|$)/);
		expect(sent).toMatch(/; SameSite=Lax/i);
		const value = decodeURIComponent(sent!.split(';')[0]!.slice(`${COOKIE}=base64-`.length));
		const stored = JSON.parse(Buffer.from(value, 'base64url').toString());
		expect(stored.access_token).toBe(fresh.access_token);
		expect(stored.refresh_token).toBe(fresh.refresh_token);
		// A shared cache must not keep a response that carries somebody's session
		expect(response.headers.get('cache-control')).toContain('no-store');
	});
});

describe('server loading', { timeout: 60_000 }, () => {
	const SENTENCE_API = 'GET /api/lang/sentence/el/hostile';
	const sentence = {
		id: 1,
		slug: 'hostile',
		target_language_code: 'el',
		text: 'plain',
		translation: '</script><script>window.pwned=1</script>',
		has_audio: false
	};

	it('renders API data without letting it break out of the page', async () => {
		answers[SENTENCE_API] = {
			status: 200,
			body: {
				sentence,
				enhanced_sentence_text:
					'<span class="word" data-word="ok" onclick="pwned()">ok</span><img src=x onerror=pwned()><a href="javascript:pwned()">x</a>',
				metadata: {}
			}
		};
		const response = await get('/language/el/sentence/hostile');
		const html = await response.text();

		expect(response.status).toBe(200);
		// The rendered text went through sanitizeHtml: nothing is left of the tag, handler or scheme ...
		const rendered = new JSDOM(html).window.document.querySelector('.hz-foreign-text');
		expect(
			Array.from<Element>(rendered?.children ?? []).map((element) => element.outerHTML)
		).toEqual([
			'<span class="word" data-word="ok">ok</span>',
			'<a rel="noopener noreferrer">x</a>'
		]);
		// ... and the copy serialized for the browser cannot close its own script tag.
		expect(html).not.toContain('<script>window.pwned');
		expect(html).toContain('&lt;/script');
	});

	it('forwards the reader token when a page loads its own data', async () => {
		answers[SENTENCE_API] = {
			status: 200,
			body: { sentence, enhanced_sentence_text: '', metadata: {} }
		};
		const session = makeSession(3600, 'reader');
		await get('/language/el/sentence/hostile', { cookie: cookieHeader(session) });
		expect(requests).toContainEqual({
			method: 'GET',
			path: '/api/lang/sentence/el/hostile',
			authorization: `Bearer ${session.access_token}`
		});
	});

	it('shows our error page, with the status, when the API fails', async () => {
		answers[SENTENCE_API] = { status: 503, body: {} };
		const response = await get('/language/el/sentence/hostile');
		expect(response.status).toBe(500);
		expect(await response.text()).toContain('Failed to load sentence');
	});

	it('answers an unknown page with 404', async () => {
		expect((await get('/no-such-page')).status).toBe(404);
	});
});

describe('redirects', { timeout: 60_000 }, () => {
	it('sends an anonymous visitor away from the admin and profile pages', async () => {
		for (const [path, target] of [
			['/admin/users', '/auth?next=/admin'],
			['/auth/profile', '/auth?next=/auth/profile']
		] as const) {
			const response = await get(path);
			expect(response.status).toBe(307);
			expect(response.headers.get('location')).toBe(target);
		}
	});

	it('sends a signed-in reader who is not an admin away from the admin pages', async () => {
		const response = await get('/admin/users', {
			cookie: cookieHeader(makeSession(3600, 'reader'))
		});
		expect(response.status).toBe(307);
		expect(response.headers.get('location')).toBe('/auth?next=/admin');
	});

	it('only follows a local `next` after login', async () => {
		const cookie = cookieHeader(makeSession(3600, 'reader'));
		const location = async (next: string) =>
			(await get(`/auth?next=${encodeURIComponent(next)}`, { cookie })).headers.get('location');
		expect(await location('/language/el/lemmas')).toBe('/language/el/lemmas');
		expect(await location('https://elsewhere.example')).toBe('/auth/profile');
		expect(await location('//elsewhere.example')).toBe('/auth/profile');
		// A browser reads these two as another site as well
		expect(await location('/\\elsewhere.example/about')).toBe('/auth/profile');
		expect(await location('/\t/elsewhere.example/about')).toBe('/auth/profile');
		expect(await location('/.//elsewhere.example/about')).toBe('/auth/profile');
		// Cannot be decoded, so cannot be a page
		expect(await location('/bad%')).toBe('/auth/profile');
		expect(await location('/language/el/wordform/α?q=ά#top')).toBe(
			'/language/el/wordform/%CE%B1?q=%CE%AC#top'
		);
		// The address of a 404 page
		expect(await location('/no-such-page')).toBe('/auth/profile');
	});

	it('gives the login form the same destination', async () => {
		const shown = async (next: string) =>
			/Attempting redirect to: ([^)]*)\)/.exec(
				await (await get(`/auth?next=${encodeURIComponent(next)}`)).text()
			)?.[1];
		expect(await shown('/language/el/lemmas')).toBe('/language/el/lemmas');
		expect(await shown('/\\elsewhere.example/about')).toBe('/auth/profile');
		expect(await shown('/no-such-page')).toBe('/auth/profile');
		expect(await shown('/bad%')).toBe('/auth/profile');
	});
});
