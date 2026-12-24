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
type StubResponse = { status: number; body: unknown; headers?: Record<string, string> };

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
let lastQuery: Record<string, string> = {};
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
		const { pathname: path, searchParams } = new URL(req.url!, 'http://stub');
		if (path.startsWith('/rest/')) lastQuery = Object.fromEntries(searchParams);
		requests.push({ method: req.method!, path, authorization: req.headers.authorization });
		const answer = answers[`${req.method} ${path}`] ?? { status: 404, body: {} };
		res.writeHead(answer.status, {
			'content-type': 'application/json',
			'access-control-allow-origin': '*', // As the API does
			// As Supabase Auth does. Without it, auth-js ignores the `code` of an error
			'x-supabase-api-version': '2024-01-01',
			...answer.headers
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

	it("gives every page the reader's profile, for their language in the menu", async () => {
		const profile = { id: 1, target_language_code: 'fr' };
		answers['GET /api/profile/current'] = { status: 200, body: { success: true, profile } };
		const cookie = cookieHeader(makeSession(3600, 'reader'));
		const html = await (await get('/about', { cookie })).text();
		expect(html).toContain('profile:{id:1,target_language_code:"fr"}');
		expect(html).not.toContain('success:true'); // The API's wrapping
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

	it.each([
		['/language/el/lemmas', '/rest/v1/lemma'],
		['/language/el/wordforms', '/rest/v1/wordform'],
		['/language/el/sentences', '/rest/v1/sentence'],
		['/language/el/phrases', '/rest/v1/phrase'],
		['/language/el/sources', '/rest/v1/sourcedir'],
		['/language/el/lemma/x', '/api/lang/lemma/el/lemma/x/metadata'],
		['/language/el/wordform/x', '/api/lang/word/el/wordform/x'],
		['/language/el/search/x', '/api/lang/word/el/wordform/x'],
		['/language/el/search?q=x', '/api/lang/el/unified_search'],
		['/language/el/sentence/x', '/api/lang/sentence/el/x'],
		['/language/el/source/x', '/api/lang/sourcedir/el/x'],
		['/language/el/source/x/y/text', '/api/lang/sourcefile/el/x/y/text'],
		['/language/el/flashcards/sentence/x', '/api/lang/el/flashcards/sentence/x'],
		['/language/el/flashcards/random', '/api/lang/el/flashcards/random'],
		['/language/el/phrase/x', '/api/lang/phrase/el/detail/x'],
		['/auth/profile', null],
		['/admin/users', null]
	])('authorizes no other request with a rejected session: %s', async (path, asksFor) => {
		answers['GET /api/lang/el/search'] = { status: 200, body: {} };
		answers['GET /api/lang/language_name/el'] = { status: 200, body: { language_name: 'Greek' } };
		answers['GET /auth/v1/user'] = {
			status: 403,
			body: { code: 'bad_jwt', message: 'invalid JWT' }
		};
		const session = makeSession(3600, 'rejected');
		await get(path, { cookie: cookieHeader(session) });

		const carriers = requests.filter((r) => r.authorization?.includes(session.access_token));
		expect(carriers.map((r) => r.path)).toEqual(['/auth/v1/user']);
		// Without this, a page that failed before asking for its data would pass
		if (asksFor) expect(requests.map((r) => r.path)).toContain(asksFor);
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
		sentence: 'plain & <b>simple</b>',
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
		const response = await get('/language/el/sentence/hostile', { cookie: cookieHeader(session) });
		// Without word links there is only the sentence itself
		const { document } = new JSDOM(await response.text()).window;
		expect(document.querySelector('.hz-foreign-text p')?.innerHTML).toBe(
			'plain &amp; &lt;b&gt;simple&lt;/b&gt;'
		);
		expect(document.title).toContain('plain & <b>simple</b>');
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

	it('lets an admin into the admin area', async () => {
		answers['GET /api/admin/whoami'] = { status: 200, body: { is_admin: true } };
		const cookie = cookieHeader(makeSession(3600, 'admin'));
		expect((await get('/admin', { cookie })).status).toBe(200);
	});

	it.each([
		{ status: 200, body: { is_admin: false } },
		{ status: 403, body: {} }
	])('tells a signed-in reader who is not an admin so, without a redirect: %o', async (answer) => {
		answers['GET /api/admin/whoami'] = answer;
		const response = await get('/admin/users', {
			cookie: cookieHeader(makeSession(3600, 'reader'))
		});
		expect(response.status).toBe(403);
		expect(await response.text()).toContain('403 - This page is for admins only');
	});

	it.each([
		['the API is down', { status: 500, body: {} }],
		['the API does not accept the session', { status: 401, body: {} }],
		['the answer is not a yes or no', { status: 200, body: { is_admin: 'false' } }],
		['the answer is not an object', { status: 200, body: null }]
	])('lets nobody into the admin area when the check fails: %s', async (_, answer) => {
		answers['GET /api/admin/whoami'] = answer;
		const response = await get('/admin/users', {
			cookie: cookieHeader(makeSession(3600, 'admin'))
		});
		expect(response.status).toBe(503);
		const html = await response.text();
		expect(html).toContain('503 - Could not check whether you are an admin');
		expect(html).not.toContain('href="/admin"');
	});

	it('goes from a search for a word that exists to its page', async () => {
		for (const [body, target] of [
			[{ status: 'found', data: { wordform_metadata: { wordform: 'άλφα' } } }, 'άλφα'],
			[{ status: 'redirect', data: { wordform: 'βήτα' } }, 'βήτα']
		] as const) {
			answers['GET /api/lang/word/el/wordform/x'] = { status: 200, body };
			const response = await get('/language/el/search/x');
			expect(response.status).toBe(302);
			expect(response.headers.get('location')).toBe(
				`/language/el/wordform/${encodeURIComponent(target)}`
			);
		}
	});

	it('goes from the search box to a word that exists', async () => {
		answers['GET /api/lang/el/search'] = { status: 200, body: {} };
		for (const [body, target] of [
			[{ status: 'found', data: { wordform_metadata: { wordform: 'ά', lemma: 'ά' } } }, 'lemma/ά'],
			[
				{ status: 'found', data: { wordform_metadata: { wordform: 'ά', lemma: 'β' } } },
				'wordform/ά'
			],
			[{ status: 'redirect', data: { wordform: 'ά' } }, 'wordform/ά']
		] as const) {
			answers['GET /api/lang/el/unified_search'] = { status: 200, body };
			requests = [];
			const response = await get('/language/el/search?q=x');
			expect(requests.filter(({ path }) => path.endsWith('/unified_search'))).toHaveLength(1);
			expect(response.status).toBe(302);
			expect(response.headers.get('location')).toBe(encodeURI(`/language/el/${target}`));
		}
	});

	it('goes on to the word that the API names instead', async () => {
		answers['GET /api/lang/word/el/wordform/x'] = {
			status: 200,
			body: { status: 'redirect', data: { wordform: 'βήτα' } }
		};
		const response = await get('/language/el/wordform/x');
		expect(response.headers.get('location')).toBe(
			`/language/el/wordform/${encodeURIComponent('βήτα')}`
		);
	});

	it.each([
		{ status: 'found', data: {} },
		{ status: 'redirect', data: {} }
	])('reports a search answer that names no word as an error: %o', async (body) => {
		answers['GET /api/lang/word/el/wordform/x'] = { status: 200, body };
		expect((await get('/language/el/search/x')).status).toBe(500);
		if (body.status === 'redirect') {
			expect((await get('/language/el/wordform/x')).status).toBe(500);
		}
	});

	it('goes from a word with several matches to the search page', async () => {
		answers['GET /api/lang/word/el/wordform/x'] = {
			status: 200,
			body: { status: 'multiple_matches', data: {} }
		};
		const response = await get('/language/el/wordform/x');
		expect(response.status).toBe(302);
		expect(response.headers.get('location')).toBe('/language/el/search/x');
	});

	it('answers 404, not 500, when the API says a phrase or a flashcard source does not exist', async () => {
		answers['GET /api/lang/phrase/el/detail/x'] = {
			status: 404,
			body: { description: 'No such phrase' }
		};
		answers['GET /api/lang/el/flashcards/landing'] = {
			status: 404,
			body: { error: 'No such source' }
		};
		for (const [path, message] of [
			['/language/el/phrase/x', 'No such phrase'],
			['/language/el/flashcards?sourcefile=x', 'No such source']
		] as const) {
			const response = await get(path);
			expect(response.status).toBe(404);
			expect(await response.text()).toContain(message);
		}
	});

	it.each([
		[0, false],
		[2, true]
	])('offers flashcards for a folder with %i words: %s', async (lemma_count, offered) => {
		answers['GET /api/lang/el/flashcards/landing'] = {
			status: 200,
			body: {
				target_language_code: 'el',
				language_name: 'Greek',
				sourcefile: null,
				sourcedir: { slug: 'x', name: 'X' },
				lemma_count
			}
		};
		const html = await (await get('/language/el/flashcards?sourcedir=x')).text();
		expect(html.includes('Start Flashcards')).toBe(offered);
		expect(html.includes('no words to practice here yet')).toBe(!offered);
	});

	// What the browser asks for when the reader clicks a link. `invalidated` has a digit for each
	// layout and one for the page: 0 for what the browser already has
	const data = async (path: string, invalidated: string, cookie: string) => {
		const url = `${path}/__data.json?next=/admin&x-sveltekit-invalidated=${invalidated}`;
		return (await get(url, { cookie })).json();
	};

	it('shows the login page when the session was rejected while a tab was open', async () => {
		answers['GET /auth/v1/user'] = {
			status: 403,
			body: { code: 'bad_jwt', message: 'invalid JWT' }
		};
		// The browser still has the signed-in layout, so only the server can tell. Were it left to
		// the browser, it would go back to /admin, and from there to login again
		const answer = await data('/auth', '01', cookieHeader(makeSession(3600, 'rejected')));
		expect(answer.type).toBe('data');
		expect(JSON.stringify(answer.nodes[1])).toContain('"/admin"');
	});

	it('has no link that fetches a page before it is clicked', async () => {
		answers['GET /api/admin/whoami'] = { status: 200, body: { is_admin: true } };
		const cookie = cookieHeader(makeSession(3600, 'admin'));
		for (const path of ['/about', '/admin', '/admin/users']) {
			const { document } = new JSDOM(await (await get(path, { cookie })).text()).window;
			const links = [...document.querySelectorAll('a[href]')];
			expect(links.length).toBeGreaterThan(0);
			for (const link of links) {
				// SvelteKit goes by the nearest element that has the attribute
				const nearest = link.closest('[data-sveltekit-preload-data]');
				expect(nearest?.getAttribute('data-sveltekit-preload-data'), link.outerHTML).toBe('off');
			}
		}
	});

	it('has the browser ask again on each admin page', async () => {
		answers['GET /api/admin/whoami'] = { status: 200, body: { is_admin: true } };
		const answer = await data('/admin', '011', cookieHeader(makeSession(3600, 'admin')));
		expect(answer.nodes[1].uses).toMatchObject({ url: 1 });
	});

	it('only follows a local `next` after login', async () => {
		const cookie = cookieHeader(makeSession(3600, 'reader'));
		const location = async (next: string) =>
			(await get(`/auth?next=${encodeURIComponent(next)}`, { cookie })).headers.get('location');
		expect(await location('/language/el/lemmas')).toBe('/language/el/lemmas');
		expect(await location('/')).toBe('/');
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
	});

	it('goes back to the same search or word after login', async () => {
		const cookie = cookieHeader(makeSession(3600, 'reader'));
		answers['GET /api/lang/el/search'] = { status: 200, body: { target_language_name: 'Greek' } };
		const word = encodeURIComponent('a&b?#+ά');
		answers[`GET /api/lang/word/el/wordform/${word}`] = {
			status: 401,
			body: { authentication_required_for_generation: true }
		};
		for (const path of [`/language/el/search?q=${word}`, `/language/el/wordform/${word}`]) {
			const { document } = new JSDOM(await (await get(path)).text()).window;
			const links = [...document.querySelectorAll('a[href^="/auth?next="]')];
			expect(links.length).toBeGreaterThan(1); // One is at the top of every page
			for (const link of links) {
				const response = await get(link.getAttribute('href')!, { cookie });
				expect(response.headers.get('location')).toBe(path);
			}
		}
	});

	it('gives the login form the same destination', async () => {
		const shown = async (next: string) =>
			/Attempting redirect to: ([^)]*)\)/.exec(
				await (await get(`/auth?next=${encodeURIComponent(next)}`)).text()
			)?.[1];
		expect(await shown('/language/el/lemmas')).toBe('/language/el/lemmas');
		expect(await shown('/')).toBe('/');
		expect(await shown('/\\elsewhere.example/about')).toBe('/auth/profile');
	});
});

it.each([
	['lemmas', 'lemma.asc'],
	['wordforms', 'wordform.asc'],
	['sentences', 'updated_at.desc'],
	['phrases', 'updated_at.desc'],
	['sources', 'updated_at.desc']
])(
	'sends the list of %s with its rows and its language',
	async (list, order) => {
		const text = { lemma: 'άλφα', wordform: 'άλφα', sentence: 'άλφα', canonical_form: 'άλφα' };
		const row = {
			id: 1,
			slug: 'a',
			path: 'άλφα',
			commonality: null,
			created_by_id: USER.id,
			...text
		};
		for (const table of ['lemma', 'wordform', 'sentence', 'phrase', 'sourcedir']) {
			answers[`GET /rest/v1/${table}`] = {
				status: 200,
				body: [row],
				headers: { 'content-range': '0-99/150' }
			};
		}
		answers['GET /api/lang/language_name/el'] = {
			status: 200,
			body: { code: 'el', name: 'Greek (modern)' }
		};
		const response = await get(`/language/el/${list}`);
		const { document } = new JSDOM(await response.text()).window;
		expect(document.querySelector('h1')!.textContent).toContain('Greek (modern)');
		expect(document.title).toContain('Greek (modern)');
		expect(document.querySelector('.alert-danger')).toBeNull();
		expect(document.querySelector('tbody')!.textContent).toContain('άλφα');
		expect(document.querySelector('.page-total')!.textContent).toBe('/2');
		expect(document.querySelector('.page-input')!.getAttribute('value')).toBe('1');
		expect(lastQuery).toMatchObject({
			target_language_code: 'eq.el',
			order: `${order},id.asc`,
			offset: '0',
			limit: '100'
		});

		for (const path in answers)
			if (path.includes('/rest/')) answers[path] = { status: 500, body: {} };
		expect((await get(`/language/el/${list}`)).status).toBe(500); // not an empty list
	},
	60_000
);
