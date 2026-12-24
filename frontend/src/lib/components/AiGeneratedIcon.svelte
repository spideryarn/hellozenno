<script lang="ts">
	import Robot from 'phosphor-svelte/lib/Robot';
	import User from 'phosphor-svelte/lib/User';

	let { aiGenerated }: { aiGenerated: boolean } = $props();
</script>

<span
	title={aiGenerated ? 'AI-generated content' : 'Human-generated content'}
	style="cursor:help;display:inline-flex;"
>
	{#if aiGenerated}
		<Robot weight="fill" size={16} color="var(--hz-color-accent-lavender)" />
	{:else}
		<User weight="fill" size={16} color="var(--hz-color-accent-peach)" />
	{/if}
</span>
