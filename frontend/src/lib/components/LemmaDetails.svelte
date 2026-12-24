<script lang="ts">
  import { onMount } from 'svelte';
  import { getLemmaMetadata } from '$lib/api';
  import { getLoginUrl } from '$lib/navigation';
  import { LemmaContent, LoadingSpinner } from '$lib';
  import { browser } from '$app/environment';
  import { page } from '$app/stores';
  import { trackPresence } from '$lib/still-here';
  import type { Lemma } from '$lib/types';
  import type { Session } from '@supabase/supabase-js';
  
  export let lemma_metadata: Lemma | null;
  export let target_language_code: string;
  export let lemma: string | null = null;
  export let session: Session | null = null; // Auth session
  
  const ifStillHere = trackPresence();
  let isLoading = false;
  let error: string | null = null;
  let authError = false;
  let completeData: Lemma | null = null;
  let generationInProgress = false;
  
  // Merged data combines the original metadata with fetched complete data
  // Note: displayData may be an empty object {} if no data is available
  $: displayData = (completeData || lemma_metadata || {}) as Partial<Lemma>;
  $: hasLemma = !!lemma || !!lemma_metadata?.lemma;
  $: lemmaValue = lemma || lemma_metadata?.lemma;
  $: isLoggedIn = !!session;
  // Fix for showing empty sections when is_complete is false
  $: needsComplete = hasLemma && lemma_metadata && lemma_metadata.is_complete === false;
  $: canFetch = isLoggedIn && hasLemma;
  // Update generationInProgress when the data indicates it
  $: if (displayData?.generation_in_progress) {
    generationInProgress = true;
    // Set a timer to retry after a delay if generation is in progress
    if (browser && !isLoading) {
      setTimeout(() => {
        if (import.meta.env.DEV) console.log('Retrying fetch after delay for in-progress generation');
        fetchCompleteData();
        // We don't need additional code here since fetchCompleteData now always reloads 
        // the page when it gets a response from the backend
      }, 5000); // 5 second delay
    }
  } else {
    generationInProgress = false;
  }
  
  // We'll handle page reloads directly in the fetch handlers
  // Use $page store for SSR-safe URL construction
  $: loginUrl = getLoginUrl($page.url);
  
  
  onMount(async () => {
    // Try to fetch complete data automatically if the user is logged in
    // and the lemma needs completion
    if (import.meta.env.DEV) console.log('LemmaDetails onMount - canFetch:', canFetch, 'needsComplete:', needsComplete, 'browser:', browser);
    
    if (canFetch && needsComplete && browser) {
      if (import.meta.env.DEV) console.log('Automatically fetching complete lemma data for:', lemmaValue);
      fetchCompleteData();
      // We don't need to check for success or reload here since fetchCompleteData
      // now handles the page reload after getting a response from the backend
    }
  });
  
  async function fetchCompleteData() {
    if (!hasLemma || !browser || !lemmaValue) return false;
    
    isLoading = true;
    error = null;
    authError = false;
    
    try {
      // Use page.data.supabase to ensure auth token is included
      const supabaseClient = $page.data.supabase;
      if (import.meta.env.DEV) console.log(`Fetching complete data for lemma: ${lemmaValue} (target: ${target_language_code})`);
      
      completeData = await getLemmaMetadata(supabaseClient ?? null, target_language_code, lemmaValue);
      if (import.meta.env.DEV) console.log('Received lemma data:', completeData);
      
      // If response includes authentication_required_for_generation even with a session,
      // it means the API couldn't verify our token
      if (completeData?.authentication_required_for_generation) {
        if (import.meta.env.DEV) console.log('API returned auth required flag despite having session:', completeData);
        authError = true;
        isLoading = false;
        return false;
      }
      
      // IMPORTANT: Always reload the page after we get a response from the backend
      // This ensures we have fresh data from the server
      if (browser && !authError) {
        if (import.meta.env.DEV) console.log('Reloading page to show fresh lemma data');
        setTimeout(() => {
          ifStillHere(() => window.location.reload());
        }, 500);
      }
      
      isLoading = false;
      return true; // Signal successful fetch
    } catch (err) {
      console.error('Error fetching lemma details:', err);
      isLoading = false;
      
      if (err && typeof err === 'object' && 'status' in err && err.status === 401) {
        if (import.meta.env.DEV) console.log('Auth error when fetching lemma details:', err);
        authError = true;
      } else {
        error = (err && typeof err === 'object' && 'message' in err && typeof err.message === 'string') 
          ? err.message 
          : 'Failed to load lemma data';
      }
      
      return false; // Signal failed fetch
    }
  }
</script>

<hr class="mt-5 mb-4" />
<div class="row mb-4">
  <div class="col">
    <h2>Dictionary Form Details</h2>
  </div>
</div>

<!-- Different states based on data and auth -->
{#if isLoading}
  <div class="loading-state p-4 mb-4 text-center">
    <LoadingSpinner />
    <p class="mt-2">Loading complete lemma details...</p>
    {#if isLoggedIn}
      <p class="small text-muted">We're asking the AI for them, which can take a minute.</p>
    {/if}
  </div>
{:else if generationInProgress}
  <div class="loading-state p-4 mb-4 text-center">
    <LoadingSpinner />
    <p class="mt-2">Generating lemma details. This may take some time...</p>
    <p class="small text-muted">Generation is happening on the server. This will automatically update when complete.</p>
  </div>
{:else if authError}
  <div class="alert alert-warning mb-4">
    <p class="mb-2">Authentication required to generate complete lemma details.</p>
    {#if isLoggedIn}
      <p class="small mb-2">You're logged in, but we had trouble authenticating your session with the API.</p>
      <button class="btn btn-sm btn-primary me-2" on:click={fetchCompleteData}>
        Try Again
      </button>
      <a href={loginUrl} class="btn btn-sm btn-outline-primary">
        Re-login
      </a>
    {:else}
      <a href={loginUrl} class="btn btn-sm btn-primary">Login</a>
    {/if}
  </div>
{:else if error}
  <div class="alert alert-danger mb-4">
    {error}
    <button class="btn btn-sm btn-primary ms-2" on:click={fetchCompleteData}>
      Retry
    </button>
  </div>
{:else if hasLemma && displayData.is_complete === true}
  <!-- Use the shared LemmaContent component - only show if complete or not needing completion -->
  <LemmaContent 
    lemma_metadata={displayData}
    {target_language_code}
    showFullLink={true}
    isAuthError={false}
  >
    <!-- Pass login prompt via slot if needed -->
    <div slot="auth-prompt">
      <!-- We no longer need this since we handle incomplete lemmas separately -->
    </div>
  </LemmaContent>
{:else if hasLemma && !displayData.is_complete}
  <!-- Incomplete lemma - show prompt to complete it -->
  <div class="alert alert-info mb-4">
    <p>Additional lemma details are available.</p>
    <button class="btn btn-sm btn-primary" on:click={() => {
      fetchCompleteData();
    }} disabled={isLoading}>
      {#if isLoading}
        <span style="display: inline-flex; margin-right: 8px; transform: scale(0.5);">
          <LoadingSpinner />
        </span>
        Loading...
      {:else}
        Complete Lemma Details
      {/if}
    </button>
  </div>
{:else if !isLoggedIn}
  <!-- No lemma and not logged in -->
  <div class="alert alert-info mb-4">
    <p>Login to generate lemma information.</p>
    <a href={loginUrl} class="btn btn-sm btn-primary">Login</a>
  </div>
{:else}
  <!-- No lemma but logged in - unusual state -->
  <div class="alert alert-warning mb-4">
    <p>No lemma information available for this wordform.</p>
  </div>
{/if}

<style>
  .loading-state {
    border: 1px solid var(--hz-color-border-subtle);
    border-radius: 0.375rem;
    background-color: rgba(var(--hz-color-primary-green-rgb), 0.03);
  }
</style>