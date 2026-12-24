/** An answer that arrives after the reader has left must not reload, or replace, the page they went to. */
import { fireEvent, render, screen } from '@testing-library/svelte';
import { navigating } from '$app/stores';
import type { Writable } from 'svelte/store';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import LemmaDetails from '$lib/components/LemmaDetails.svelte';
import SourcedirHeader from '$lib/components/SourcedirHeader.svelte';
import Sourcedir from './[target_language_code]/source/[sourcedir_slug]/+page.svelte';
import SourcefileHeader from './[target_language_code]/source/[sourcedir_slug]/[sourcefile_slug]/components/SourcefileHeader.svelte';
import Flashcard from './[target_language_code]/flashcards/sentence/[slug]/+page.svelte';

vi.mock('pdfjs-dist', () => ({ GlobalWorkerOptions: {} }));
vi.mock('svelte/transition', () => ({ slide: () => ({ duration: 0 }) }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', async () => {
	const { readable, writable } = await import('svelte/store');
	return {
		navigating: writable(null),
		page: readable({ url: new URL('http://localhost/language/el'), params: {}, data: {} })
	};
});

let answer: (response: Response) => void;
const fetch = vi.fn(() => new Promise<Response>((resolve) => (answer = resolve)));
const alert = vi.fn();
const location = { href: 'here', search: '', reload: vi.fn() };
beforeEach(() => {
	vi.useFakeTimers();
	fetch.mockClear();
	alert.mockClear();
	vi.stubGlobal('alert', alert);
	vi.stubGlobal('fetch', fetch);
	vi.stubGlobal('location', location);
	location.href = 'here';
	location.reload.mockClear();
});
afterEach(() => {
	setNavigating(null);
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

const when = [
	'before the answer',
	'just after the answer',
	'slowly',
	'nearly',
	'until a login refresh',
	'never'
];
const setNavigating = (to: object | null) =>
	(navigating as unknown as Writable<object | null>).set(to);

const stays = (leaves: string) => ['nearly', 'until a login refresh', 'never'].includes(leaves);

/** What the late answer did */
async function resultOf(leave: () => void, response: Response, leaves: string) {
	if (leaves === 'before the answer') leave();
	// SvelteKit keeps a page until the next one has loaded
	if (leaves === 'slowly' || leaves === 'nearly')
		setNavigating({ complete: new Promise(() => {}) });
	// which it then gives up on, but without clearing `navigating`
	if (leaves === 'until a login refresh') {
		const complete = Promise.reject(new Error());
		complete.catch(() => {});
		setNavigating({ complete });
	}
	answer(response);
	await vi.advanceTimersByTimeAsync(100);
	if (leaves === 'just after the answer') leave();
	await vi.advanceTimersByTimeAsync(10_000);
	if (leaves === 'slowly') leave();
	if (leaves !== 'until a login refresh') setNavigating(null);
	await vi.advanceTimersByTimeAsync(0);
	return {
		requests: fetch.mock.calls.length,
		reloads: location.reload.mock.calls.length,
		opened: location.href
	};
}

it.each(when)('the details of a word, when the reader leaves %s', async (leaves) => {
	const { unmount } = render(LemmaDetails, {
		lemma_metadata: { lemma: 'x', is_complete: false } as never,
		target_language_code: 'el',
		session: {} as never
	});
	const response = Response.json({ lemma_metadata: { lemma: 'x', is_complete: true } });
	expect(await resultOf(unmount, response, leaves)).toEqual({
		requests: 1,
		reloads: stays(leaves) ? 1 : 0,
		opened: 'here'
	});
});

it.each(
	when.flatMap((leaves) => [
		[leaves, 200],
		[leaves, 401]
	]) as [string, number][]
)('ignoring a word on a flashcard, when the reader leaves %s: %i', async (leaves, status) => {
	const { unmount } = render(Flashcard, {
		data: {
			metadata: { target_language_code: 'el', language_name: 'Greek' },
			sentence: 'x',
			translation: 'x',
			slug: 'x',
			lemma_words: ['x'],
			recognized_words: []
		}
	} as never);
	await fireEvent.keyDown(window, { key: 'ArrowRight' });
	await fireEvent.keyDown(window, { key: 'ArrowRight' });
	await fireEvent.click(screen.getAllByRole('button', { name: /ignore/i })[0]);
	await vi.advanceTimersByTimeAsync(0);
	const next = status === 200 ? '/language/el/flashcards/random' : '/auth?next=%2Flanguage%2Fel';
	expect(await resultOf(unmount, Response.json({}, { status }), leaves)).toEqual({
		requests: 1,
		reloads: 0,
		opened: stays(leaves) ? next : 'here'
	});
});

const header = {
	metadata: { created_by_id: 'me' },
	target_language_code: 'el',
	sourcedir_slug: 'dir',
	data: {
		...{ session: null, user: { id: 'me' } },
		supabase: { auth: { getSession: async () => ({ data: {} }) } }
	}
};
const text = { sourcefile: { filename: 'x', sourcefile_type: 'text' }, sourcefile_slug: 'file' };
const folder = { sourcedir: { path: 'x', slug: 'dir' }, supported_languages: [], canEdit: true };
it.each(
	['before the answer', 'never'].flatMap((leaves) => [
		['text', leaves, 200],
		['text', leaves, 500],
		['folder', leaves, 200],
		['folder', leaves, 500]
	]) as ['text' | 'folder', string, number][]
)('deleting a %s, when the reader leaves %s: %i', async (what, leaves, status) => {
	vi.stubGlobal('confirm', () => true);
	const { unmount } =
		what === 'text'
			? render(SourcefileHeader, { ...header, ...text, navigation: {} } as never)
			: render(SourcedirHeader, { ...header, ...folder } as never);
	await fireEvent.click(screen.getByRole('button', { name: /^x|expand/i }));
	await fireEvent.click(screen.getByRole('button', { name: /delete/i }));
	await vi.advanceTimersByTimeAsync(0);
	const { opened } = await resultOf(unmount, Response.json({}, { status }), leaves);
	expect(opened !== 'here').toBe(stays(leaves) && status === 200);
	expect(alert).toHaveBeenCalledTimes(stays(leaves) && status === 500 ? 1 : 0);
});

const source = {
	...{ target_language_code: 'el', sourcedir: { path: 'My texts', slug: 'dir' } },
	...{ sourcefiles: [], supported_languages: [], metadata: {} }
};
it('says which upload was refused, even after the reader has left', async () => {
	const { container, unmount } = render(Sourcedir, { data: source } as never);
	const files = [new File(['x'], 'good.jpg'), new File(['x'], 'big.jpg')];
	await fireEvent.change(container.querySelector('#fileInput')!, { target: { files } });
	await vi.advanceTimersByTimeAsync(0);
	unmount();
	answer(Response.json({}));
	await vi.advanceTimersByTimeAsync(0);
	answer(new Response(null, { status: 413 }));
	await vi.advanceTimersByTimeAsync(10_000);
	const message = 'Uploaded 1 of 2 files to "My texts".\n\nbig.jpg is too big';
	expect(alert.mock.calls).toEqual([[message]]);
	expect(location).toMatchObject({ href: 'here' });
	expect(location.reload).not.toHaveBeenCalled();
});

it.each([
	[
		'refused',
		() => Response.json({ error: 'No' }, { status: 400 }),
		/couldn't create .*"first".*No$/
	],
	['cut off', () => new Response('{"sl'), /couldn't confirm whether .*"first".*check "My texts"/],
	['created', () => Response.json({ slug: 'new' }), null]
])('a text that is %s, when another is begun meanwhile', async (_, response, message) => {
	let logIn = (_session: object) => {};
	const getSession = () => new Promise<object>((resolve) => (logIn = resolve));
	render(Sourcedir, {
		data: { ...source, session: {}, supabase: { auth: { getSession } } }
	} as never);
	const create = () => screen.getByRole('button', { name: /Creat(e|ing\.\.\.)$/ });
	const fill = async (text: string) => {
		await fireEvent.click(screen.getByRole('button', { name: 'Create From Text' }));
		for (const field of [/^Title/, /^Description/, /^Text Content/])
			await fireEvent.input(screen.getByLabelText(field), { target: { value: text } });
	};
	await fill('first');
	await fireEvent.click(create());
	await fireEvent.click(screen.getByRole('button', { name: 'Close' }));
	await fill('second');
	logIn({ data: {} });
	await vi.advanceTimersByTimeAsync(0);
	const [, request] = fetch.mock.calls[0] as unknown as [string, { body: string }];
	const sent = { title: 'first', text_target: 'first', description: 'first' };
	expect(JSON.parse(request.body)).toEqual(sent);
	answer(response());
	await vi.advanceTimersByTimeAsync(0);
	expect(alert.mock.calls).toEqual(message ? [[expect.stringMatching(message)]] : []);
	expect(location.href).toBe(message ? 'here' : '/language/el/source/dir/new');
	if (message) expect(create()).toBeEnabled();
	else expect(create()).toBeDisabled(); // or a second click would create it twice
});
