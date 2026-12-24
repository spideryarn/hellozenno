import { onDestroy } from 'svelte';

/**
 * Call while a component starts. The function it returns says whether the component is still there. Ask it
 * before acting on a late answer, which could otherwise reload, or replace, the page that the reader went to
 * instead.
 */
export function trackPresence() {
	let here = true;
	onDestroy(() => (here = false));
	return () => here;
}
