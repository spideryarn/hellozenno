/** An answer that arrives after the reader has left must not reload, or replace, the page they went to. */
import { fireEvent, render, screen } from '@testing-library/svelte';
import { navigating } from '$app/stores';
import type { Writable } from 'svelte/store';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import LemmaDetails from '$lib/components/LemmaDetails.svelte';
import Flashcard from './[target_language_code]/flashcards/sentence/[slug]/+page.svelte';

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
const location = { href: 'here', search: '', reload: vi.fn() };
beforeEach(() => {
	vi.useFakeTimers();
	fetch.mockClear();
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

const when = ['before the answer', 'just after the answer', 'slowly', 'nearly', 'never'];
const setNavigating = (to: object | null) =>
	(navigating as unknown as Writable<object | null>).set(to);

const stays = (leaves: string) => leaves === 'nearly' || leaves === 'never';

/** What the late answer did */
async function resultOf(leave: () => void, response: Response, leaves: string) {
	if (leaves === 'before the answer') leave();
	// SvelteKit keeps a page until the next one has loaded
	if (leaves === 'slowly' || leaves === 'nearly') setNavigating({});
	answer(response);
	await vi.advanceTimersByTimeAsync(100);
	if (leaves === 'just after the answer') leave();
	await vi.advanceTimersByTimeAsync(10_000);
	if (leaves === 'slowly') leave();
	setNavigating(null);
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
