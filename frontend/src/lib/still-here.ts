import { navigating } from '$app/stores';
import { onDestroy } from 'svelte';
import { get } from 'svelte/store';

/**
 * Call while a component starts. The function it returns acts on a late answer, but only if the reader is
 * still on this page. Otherwise it could reload, or replace, the page that they went to instead.
 */
export function trackPresence() {
	let here = true;
	onDestroy(() => (here = false));
	return async (action: () => unknown) => {
		// SvelteKit keeps this page until the next one has loaded, and the reader may yet stay
		let stop = () => {};
		await new Promise<void>((resolve) => {
			stop = navigating.subscribe((navigation) => {
				if (!navigation) return resolve();
				// If the login is refreshed meanwhile, SvelteKit gives up, but leaves `navigating` set
				navigation.complete.catch(() => get(navigating) === navigation && resolve());
			});
		});
		stop();
		if (here) await action();
	};
}
