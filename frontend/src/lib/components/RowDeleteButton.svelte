<script lang="ts">
	/** Delete button for a DataGrid row */
	import Trash from 'phosphor-svelte/lib/Trash';

	let { label, onDelete }: { label: string; onDelete: () => void } = $props();

	// The whole row is a link, so the click has to stop here. Hence also the capture phase: Svelte
	// handles an ordinary `onclick` further up the page
	function handleClick(event: MouseEvent) {
		event.preventDefault();
		event.stopPropagation();
		onDelete();
	}
</script>

<button
	type="button"
	class="btn btn-sm btn-danger"
	aria-label={label}
	title={label}
	onclickcapture={handleClick}
>
	<Trash size={16} />
</button>

<style>
	button {
		padding: 0.25rem 0.5rem;
	}
	button:hover {
		background-color: var(--bs-danger-dark, #bb2d3b);
	}
</style>
