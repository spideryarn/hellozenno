<script lang="ts">
	/** Shown when a word's page is slow to open, as the server is then probably asking the AI about it. */
	import { navigating } from '$app/stores';

	let { signedIn }: { signedIn: boolean } = $props(); // the AI is only asked for signed-in people

	const opening = $derived(
		signedIn && /\/(lemma\/|wordform\/|search)/.test($navigating?.to?.route.id ?? '')
	);
	let slow = $state(false);

	$effect(() => {
		if (!opening) return;
		const timer = setTimeout(() => (slow = true), 2000);
		return () => {
			clearTimeout(timer);
			slow = false;
		};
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
				Still loading. If we don't have all of this word's details yet, we're asking the AI for
				them, which can take a minute.
			</span>
		</div>
	{/if}
</div>
