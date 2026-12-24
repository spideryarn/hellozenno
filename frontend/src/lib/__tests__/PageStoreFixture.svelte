<script lang="ts">
	import { page } from '$lib/page-store';
	export let label = 'path';
	$: loginUrl = `/auth?next=${encodeURIComponent($page.url.pathname)}`;
</script>

<p data-testid={label}>{loginUrl} {$page.data.language_name}</p>
