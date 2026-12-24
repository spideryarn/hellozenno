import { navigating } from '$app/stores';
import { onDestroy } from 'svelte';
import { get } from 'svelte/store';

/**
 * Call while a component starts. The function it returns says whether the reader is still on its page, and
 * not on the way to another. Ask it before acting on a late answer, which could otherwise reload, or
 * replace, the page that the reader went to instead.
 */
export function trackPresence() {
	let here = true;
	onDestroy(() => (here = false));
	return () => here && !get(navigating);
}
