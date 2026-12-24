import { render, screen } from '@testing-library/svelte';
import * as stores from '$app/stores';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import { expect, it, vi } from 'vitest';
import AskingAiNotice from './AskingAiNotice.svelte';

vi.mock('$app/stores', async () => {
	const { writable } = await import('svelte/store');
	return { navigating: writable(null) };
});
const navigating = stores.navigating as unknown as Writable<object | null>;

const language = '/language/[target_language_code]';

async function wait(route: string | null, ms: number) {
	navigating.set(route === null ? null : { to: { route: { id: language + route } } });
	await tick();
	await vi.advanceTimersByTimeAsync(ms);
	return screen.getByRole('status').textContent?.includes('asking the AI') ?? false;
}

it('says so when a word is slow to open, until it opens', async () => {
	vi.useFakeTimers();
	const { rerender } = render(AskingAiNotice, { signedIn: true });

	expect(await wait('/lemma/[lemma]', 1000)).toBe(false);
	expect(await wait(null, 60_000)).toBe(false); // it opened quickly
	expect(await wait('/lemmas', 60_000)).toBe(false); // lists never ask the AI

	// A search can redirect to the word's page: one wait, not two
	expect(await wait('/search/[wordform]', 1500)).toBe(false);
	expect(await wait('/wordform/[wordform]', 1000)).toBe(true);
	expect(await wait(null, 0)).toBe(false);

	expect(await wait('/search', 2000)).toBe(true);
	expect(await wait(null, 0)).toBe(false);

	await rerender({ signedIn: false });
	expect(await wait('/lemma/[lemma]', 60_000)).toBe(false);
	vi.useRealTimers();
});
