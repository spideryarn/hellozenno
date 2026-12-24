<script lang="ts">
  import type { FailedWord } from '$lib/processing-queue';

  export let failedWords: FailedWord[];
  export let untriedWords = 0;
</script>

{#if failedWords.length > 0}
  <div class="failed-words" role="status">
    <p>
      These words couldn't be completed. The rest of your text is saved. To try them again,
      process the text again.
    </p>
    <ul>
      {#each failedWords as { word, reason }}
        <li><strong>{word}</strong>: {reason}</li>
      {/each}
    </ul>
    {#if untriedWords > 0}
      <p>
        We stopped there, because several in a row failed. Words not tried yet: {untriedWords}.
      </p>
    {/if}
  </div>
{/if}

<style>
  .failed-words {
    margin-top: 0.5rem;
    font-size: 0.9rem;
  }

  .failed-words p,
  .failed-words ul {
    margin-bottom: 0.25rem;
  }
</style>
