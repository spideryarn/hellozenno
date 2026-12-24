<script lang="ts">
  /** A page inside the language layout, as SvelteKit renders it */
  import type { Component } from 'svelte';
  import Layout from './[target_language_code]/+layout.svelte';

  let { Page, data }: { Page: Component<any>; data: any } = $props();
</script>

<Layout><Page {data} /></Layout>
