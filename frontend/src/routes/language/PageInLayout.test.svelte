<script lang="ts">
  /** A page inside the language layout, as SvelteKit renders it */
  import type { Component } from 'svelte';
  import Layout from './[target_language_code]/+layout.svelte';

  let { Page, params, data }: { Page: Component<any>; params: any; data: any } = $props();
</script>

<Layout {params}><Page {data} /></Layout>
