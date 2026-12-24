import { onDestroy } from 'svelte';

/**
 * Call while a component starts. The function it returns does nothing once the component has gone, so that
 * a late answer cannot reload, or replace, the page that the reader went to instead.
 */
export function whileHere() {
	let here = true;
	onDestroy(() => (here = false));
	return (action: () => void) => {
		if (here) action();
	};
}
