/** An answer that arrives after the reader has left must not reload, or replace, the page they went to. */
import { fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import LemmaDetails from '$lib/components/LemmaDetails.svelte';
import Flashcard from './[target_language_code]/flashcards/sentence/[slug]/+page.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', async () => {
	const { readable } = await import('svelte/store');
	return {
		page: readable({ url: new URL('http://localhost/language/el'), params: {}, data: {} })
	};
});

let answer: (response: Response) => void;
const location = { href: 'here', search: '', reload: vi.fn() };
beforeEach(() => {
	vi.useFakeTimers();
	vi.stubGlobal('fetch', () => new Promise<Response>((resolve) => (answer = resolve)));
	vi.stubGlobal('location', location);
	location.href = 'here';
	location.reload.mockClear();
});
afterEach(() => {
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

const when = ['before the answer', 'just after the answer', 'never'];

/** Whether the page was reloaded, or another opened */
async function movedOn(leave: () => void, response: Response, leaves: string) {
	if (leaves === when[0]) leave();
	answer(response);
	await vi.advanceTimersByTimeAsync(100);
	if (leaves === when[1]) leave();
	await vi.advanceTimersByTimeAsync(10_000);
	return location.reload.mock.calls.length > 0 || location.href !== 'here';
}

it.each(when)('the details of a word, when the reader leaves %s', async (leaves) => {
	const { unmount } = render(LemmaDetails, {
		lemma_metadata: { lemma: 'x', is_complete: false } as never,
		target_language_code: 'el',
		session: {} as never
	});
	const response = Response.json({ lemma_metadata: {}, generation_in_progress: true });
	expect(await movedOn(unmount, response, leaves)).toBe(leaves === 'never');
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
	expect(await movedOn(unmount, Response.json({}, { status }), leaves)).toBe(leaves === 'never');
});
