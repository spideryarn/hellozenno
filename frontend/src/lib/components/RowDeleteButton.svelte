<script lang="ts">
	/** Delete button for a DataGrid row. The page listens for clicks on `className`. */
	import Trash from 'phosphor-svelte/lib/Trash';

	let {
		label,
		className,
		...data
	}: { label: string; className: string; [key: `data-${string}`]: string } = $props();
</script>

<button {...data} class="btn btn-sm btn-danger {className}" aria-label={label} title={label}>
	<Trash size={16} />
</button>
