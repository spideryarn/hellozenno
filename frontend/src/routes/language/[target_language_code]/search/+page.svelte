<script lang="ts">
  import type { PageData } from './$types';
  import { getLoginUrl } from '$lib/navigation';
  import type { SearchResult } from '$lib/types';
  import { page } from '$app/stores';
  import { SITE_NAME } from '$lib/config';
  import { truncate } from '$lib/utils';
  import SearchBarMini from '$lib/components/SearchBarMini.svelte';
  import { Breadcrumbs, type BreadcrumbItem } from '$lib';
  
  export let data: PageData;
  $: query = data.query;
  $: targetLanguageCode = data.target_language_code;
  $: langName = data.langName ?? 'Language';
  // The server has already searched. Searching here too would ask the AI twice
  $: result = (data.initialResult ?? {
    status: 'empty_query',
    query: '',
    target_language_code: targetLanguageCode,
    target_language_name: langName,
    data: {}
  }) as SearchResult;
  $: suggestions =
    result.status === 'multiple_matches'
      ? [
          ...new Set([
            ...(result.data.target_language_results?.possible_misspellings ?? []),
            ...(result.data.english_results?.possible_misspellings ?? [])
          ])
        ]
      : [];

  // Breadcrumb items
  $: breadcrumbItems = [
    { label: 'Home', href: '/' },
    { label: 'Languages', href: '/languages' },
    { label: langName ?? targetLanguageCode, href: `/language/${targetLanguageCode}/sources` },
    { label: 'Search' }
  ] as BreadcrumbItem[];
</script>

<svelte:head>
  <title>
    {query 
      ? `"${truncate(query, 20)}" | Search | ${langName} | ${SITE_NAME}`
      : `Search | ${langName} | ${SITE_NAME}`}
  </title>
</svelte:head>

<div class="container">
  <Breadcrumbs items={breadcrumbItems} />
  
  <h1>Search {langName || result?.target_language_name || 'Language'} Words</h1>
  
  <div class="mb-4">
    <SearchBarMini 
      targetLanguageCode={targetLanguageCode} 
      languageName={langName || result?.target_language_name || 'Language'} 
      autofocus={true}
      initialQuery={query}
    />
    
    {#if !data.session}
      <div class="alert alert-info mt-3">
        <strong>Authentication Required</strong>
        <p class="mb-0">You need to be logged in to use the search feature. This helps us manage AI usage costs.</p>
        <a href={getLoginUrl($page.url)} 
           class="btn btn-primary mt-2">
          Log in to Search
        </a>
      </div>
    {/if}
  </div>
  
  {#if result}
    <div class="search-results">
      <!-- Empty query state -->
      {#if result.status === 'empty_query'}
        <div class="card">
          <div class="card-body">
            <h5 class="card-title">Search {langName || 'Language'} Words</h5>
            <p>Enter a word to search. You can search for:</p>
            <ul>
              <li>Words in {langName || 'this language'}</li>
              <li>English words to find {langName || 'foreign language'} translations</li>
              <li>Word forms and dictionary forms (lemmas)</li>
            </ul>
            
            {#if !data.session}
              <div class="alert alert-info mt-3">
                <strong>Authentication Required</strong>
                <p class="mb-0">You need to be logged in to use the search feature. This helps us manage AI usage costs.</p>
              </div>
            {/if}
          </div>
        </div>
      
      <!-- Exact match found -->
      {:else if result.status === 'found'}
        <div class="card mb-4">
          <div class="card-header hz-card-header-primary">
            <h5 class="card-title mb-0">Match Found</h5>
          </div>
          <div class="card-body">
            <h2 class="hz-foreign-text">{result.data.wordform_metadata.wordform}</h2>
            
            <div class="wordform-details">
              <p>
                <strong>Translation:</strong> 
                {#if result.data.wordform_metadata.translations}
                  {result.data.wordform_metadata.translations.join('; ')}
                {:else}
                  No translation available
                {/if}
              </p>
              
              <p>
                <strong>Part of Speech:</strong> 
                {result.data.wordform_metadata.part_of_speech || 'Unknown'}
              </p>
              
              <p>
                <strong>Form Type:</strong> 
                {result.data.wordform_metadata.inflection_type || 'Unknown'}
              </p>
              
              <p>
                <strong>Dictionary Form (Lemma):</strong> 
                {#if result.data.wordform_metadata.lemma}
                  <a href="/language/{result.target_language_code}/lemma/{encodeURIComponent(result.data.wordform_metadata.lemma)}" class="hz-foreign-text">
                    {result.data.wordform_metadata.lemma}
                  </a>
                {:else}
                  <em>No lemma linked</em>
                {/if}
              </p>
            </div>
            
            <a href="/language/{result.target_language_code}/wordform/{encodeURIComponent(result.data.wordform_metadata.wordform)}" class="btn btn-primary mt-3">
              View full details
            </a>
          </div>
        </div>
      
      <!-- Multiple matches -->
      {:else if result.status === 'multiple_matches'}
        <!-- Target language matches -->
        {#if result.data.target_language_results?.matches?.length > 0}
          <div class="card mb-4">
            <div class="card-header hz-card-header-primary">
              <h5 class="card-title mb-0">{result.target_language_name} Matches</h5>
            </div>
            <div class="card-body">
              <ul class="list-group list-group-flush">
                {#each result.data.target_language_results.matches as match}
                  <li class="list-group-item">
                    <div class="d-flex justify-content-between align-items-center">
                      <div>
                        <a href="/language/{result.target_language_code}/wordform/{encodeURIComponent(match.target_language_wordform)}" class="h5 mb-1 hz-foreign-text">
                          {match.target_language_wordform}
                        </a>
                        <small class="text-muted d-block">
                          {match.part_of_speech || ''} • {match.inflection_type || ''}
                        </small>
                        <small class="d-block">
                          {#if match.target_language_lemma && match.target_language_lemma !== match.target_language_wordform}
                            <strong>Lemma:</strong> 
                            <a href="/language/{result.target_language_code}/lemma/{encodeURIComponent(match.target_language_lemma)}" class="hz-foreign-text">
                              {match.target_language_lemma}
                            </a>
                          {/if}
                        </small>
                      </div>
                      <div class="text-end">
                        <div class="translations">
                          {match.english ? match.english.join(", ") : ''}
                        </div>
                      </div>
                    </div>
                  </li>
                {/each}
              </ul>
            </div>
          </div>
        {/if}
        
        <!-- Possible misspellings, in either language -->
        {#if suggestions.length > 0}
          <div class="card mb-4">
            <div class="card-header hz-card-header-warning">
              <h5 class="card-title mb-0">Did you mean one of these?</h5>
            </div>
            <div class="card-body">
              <ul class="list-group list-group-flush">
                {#each suggestions as suggestion (suggestion)}
                  <li class="list-group-item">
                    <a href="/language/{result.target_language_code}/search?q={encodeURIComponent(String(suggestion))}" class="hz-foreign-text">
                      {suggestion}
                    </a>
                  </li>
                {/each}
              </ul>
            </div>
          </div>
        {/if}
        
        <!-- English translation matches -->
        {#if result.data.english_results?.matches?.length > 0}
          <div class="card mb-4">
            <div class="card-header hz-card-header-secondary">
              <h5 class="card-title mb-0">{result.target_language_name} words matching English term "{result.query}"</h5>
            </div>
            <div class="card-body">
              <ul class="list-group list-group-flush">
                {#each result.data.english_results.matches as match}
                  <li class="list-group-item">
                    <div class="d-flex justify-content-between align-items-center">
                      <div>
                        <a href="/language/{result.target_language_code}/wordform/{encodeURIComponent(match.target_language_wordform)}" class="h5 mb-1 hz-foreign-text">
                          {match.target_language_wordform}
                        </a>
                        <small class="text-muted d-block">
                          {match.part_of_speech || ''} • {match.inflection_type || ''}
                        </small>
                        <small class="d-block">
                          {#if match.target_language_lemma && match.target_language_lemma !== match.target_language_wordform}
                            <strong>Lemma:</strong> 
                            <a href="/language/{result.target_language_code}/lemma/{encodeURIComponent(match.target_language_lemma)}" class="hz-foreign-text">
                              {match.target_language_lemma}
                            </a>
                          {/if}
                        </small>
                      </div>
                      <div class="text-end">
                        <div class="translations">
                          {match.english ? match.english.join(", ") : ''}
                        </div>
                      </div>
                    </div>
                  </li>
                {/each}
              </ul>
            </div>
          </div>
        {/if}
      
      <!-- Invalid word -->
      {:else if result.status === 'invalid'}
        <div class="card mb-4">
          <div class="card-header hz-card-header-warning">
            <h5 class="card-title mb-0">No Results Found</h5>
          </div>
          <div class="card-body">
            <p>"{result.query}" did not match any words in {result.target_language_name} or English translations.</p>
            
            {#if result.data.possible_misspellings && result.data.possible_misspellings.length > 0}
              <p>Did you mean:</p>
              <ul>
                {#each result.data.possible_misspellings as suggestion (suggestion)}
                  <li>
                    <a href="/language/{result.target_language_code}/search?q={encodeURIComponent(String(suggestion))}" class="hz-foreign-text">
                      {suggestion}
                    </a>
                  </li>
                {/each}
              </ul>
            {/if}
            
            <p class="mt-3">Try another search term or check your spelling.</p>
          </div>
        </div>
      
      <!-- Error state -->
      {:else if result.status === 'error'}
        {#if result.error && result.error.includes('401 UNAUTHORIZED')}
          <div class="card mb-4">
            <div class="card-header hz-card-header-info">
              <h5 class="card-title mb-0">Login Required</h5>
            </div>
            <div class="card-body">
              <p>You need to be logged in to use the search feature.</p>
              <p>This helps us manage AI usage costs and provide better service.</p>
              <a href={getLoginUrl($page.url)} 
                 class="btn btn-primary mt-2">
                Log in to Search
              </a>
            </div>
          </div>
        {:else}
          <div class="card mb-4">
            <div class="card-header hz-card-header-warning">
              <h5 class="card-title mb-0">Search Error</h5>
            </div>
            <div class="card-body">
              <p>Sorry, we encountered an error processing your search.</p>
              <p class="text-danger">{result.error || 'Unknown error occurred'}</p>
              <p>Please try again later or with a different search term.</p>
            </div>
          </div>
        {/if}
      
      {/if}
    </div>
  {/if}
</div>

<style>
  .search-results {
    margin-bottom: 2rem;
  }
  
  .hz-foreign-text {
    font-family: var(--bs-font-sans-serif);
  }

  /* Removed unused input-action-button:hover and input-actions selectors */
</style>