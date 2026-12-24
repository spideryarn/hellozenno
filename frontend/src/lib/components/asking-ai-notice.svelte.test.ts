import { render, screen } from '@testing-library/svelte';
import * as stores from '$app/stores';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import AskingAiNotice from './AskingAiNotice.svelte';

vi.mock('$app/stores', async () => {
	const { writable } = await import('svelte/store');
	return { navigating: writable(null) };
});
const navigating = stores.navigating as unknown as Writable<object | null>;

beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
	navigating.set(null);
	vi.useRealTimers();
});

/** Starts opening a page, waits, and says whether the notice is there */
async function open(route: string, ms: number, complete: Promise<void> = new Promise(() => {})) {
	const url = new URL(`http://localhost${route}`);
	const id = `/language/[target_language_code]${url.pathname.replace(/:(\w+)/, '[$1]')}`;
	navigating.set({ to: { route: { id }, url }, complete });
	return isShownAfter(ms);
}
async function isShownAfter(ms: number) {
	await tick();
	await vi.advanceTimersByTimeAsync(ms);
	return screen.getByRole('status').textContent!.includes('asking the AI');
}

it.each([
	['/lemma/:lemma', true, true],
	['/wordform/:wordform', true, true],
	['/search/:wordform', true, true],
	['/search?q=x', true, true],
	['/search', true, false],
	['/lemmas', true, false],
	['/lemma/:lemma', false, false]
])('when %s is slow, and signed in is %s: %s', async (route, signedIn, shown) => {
	render(AskingAiNotice, { signedIn });
	expect(await open(route, 1900)).toBe(false);
	expect(await isShownAfter(200)).toBe(shown);
	navigating.set(null);
	expect(await isShownAfter(5000)).toBe(false);
});

it('times each page on its own', async () => {
	render(AskingAiNotice, { signedIn: true });
	let giveUpFirst = () => {};
	const first = new Promise<void>((_, reject) => (giveUpFirst = () => reject(new Error())));
	expect(await open('/lemma/:lemma', 2100, first)).toBe(true);
	expect(await open('/lemma/:lemma', 1900)).toBe(false);
	expect(await isShownAfter(200)).toBe(true);
	giveUpFirst();
	expect(await isShownAfter(0)).toBe(true);
});

it('goes when SvelteKit gives up on the page, which leaves `navigating` set', async () => {
	render(AskingAiNotice, { signedIn: true });
	let giveUp = () => {};
	const complete = new Promise<void>((_, reject) => (giveUp = () => reject(new Error())));
	expect(await open('/lemma/:lemma', 2100, complete)).toBe(true);
	giveUp();
	expect(await isShownAfter(0)).toBe(false);
});
