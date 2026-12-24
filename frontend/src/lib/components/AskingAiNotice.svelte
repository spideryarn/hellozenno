<script lang="ts">
	/** Shown when a word's page is slow to open, as the server is then probably asking the AI about it. */
	import type { NavigationTarget } from '@sveltejs/kit';
	import { navigating } from '$app/stores';

	let { signedIn }: { signedIn: boolean } = $props(); // the AI is only asked for signed-in people

	let slow = $state(false);

	/** Whether the server may ask the AI before it answers */
	const mayAskAi = (to: NavigationTarget | null) =>
		/\/(lemma|wordform|search)\/\[/.test(to?.route.id ?? '') ||
		(!!to?.route.id?.endsWith('/search') && !!to.url.searchParams.get('q'));

	$effect(() => {
		const navigation = $navigating;
		if (!navigation || !signedIn || !mayAskAi(navigation.to)) return;
		let current = true;
		const timer = setTimeout(() => (slow = true), 2000);
		const stop = () => {
			if (!current) return;
			current = false;
			clearTimeout(timer);
			slow = false;
		};
		// If the login is refreshed meanwhile, SvelteKit drops this navigation once the server answers, but
		// leaves `navigating` set
		navigation.complete.then(stop, stop);
		return stop;
	});
</script>

<!-- Always there, as screen readers only announce changes inside an existing status -->
<div
	role="status"
	class="position-fixed bottom-0 start-0 w-100 d-flex justify-content-center p-3 pe-none"
	style="z-index: 1080"
>
	{#if slow}
		<div class="alert alert-info d-flex align-items-center gap-3 mb-0 shadow">
			<div class="spinner-border spinner-border-sm flex-shrink-0" aria-hidden="true"></div>
			<span>
				Still loading. If we don't have all of this word's details yet, we may be asking the AI for
				them, which can take a minute.
			</span>
		</div>
	{/if}
</div>
