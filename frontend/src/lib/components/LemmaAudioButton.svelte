<script lang="ts">
  import { onDestroy } from 'svelte';
  import SpeakerHigh from 'phosphor-svelte/lib/SpeakerHigh';
  import LoadingSpinner from './LoadingSpinner.svelte';
  import { apiFetch, resolveApiPath } from '$lib/api';
  import { RouteName } from '$lib/generated/routes';
  import type { SupabaseClient } from '@supabase/supabase-js';
  import { LEMMA_AUDIO_SAMPLES } from '$lib/config';
  import {
    generationErrorMessage,
    hasOldRecording,
    needsAnotherClick,
    playAudioSequence,
    shuffle,
    type PlaybackHandle,
  } from '$lib/audioSequence';

  export let target_language_code: string;
  export let lemma: string;
  export let supabaseClient: SupabaseClient | null = null;
  export let className: string = '';
  export let iconSize: number = 18;

  let isGeneratingAudio = false;
  let isPlayingAudio = false;
  let progressCount = 0;
  let totalToPlay = LEMMA_AUDIO_SAMPLES;
  let errorMessage: string | null = null;
  let playbackHandle: PlaybackHandle | null = null;

  // Recordings the browser refused to play. The next click plays them without fetching anything
  // first, or it could refuse again.
  let blockedUrls: string[] = [];

  // Changes when the button is given other text or removed, so that a recording still being made
  // for the old text isn't played
  let version = 0;
  type Variant = { id: number; provider: string; metadata: Record<string, any>; current?: boolean; url: string };
  // The list since a better recording was made, as the public one is cached for a while
  let improved: Variant[] | null = null;
  function reset() {
    version += 1;
    playbackHandle?.cancel();
    blockedUrls = [];
    improved = null;
    errorMessage = null;
    isGeneratingAudio = false;
  }
  $: target_language_code, lemma, reset();
  onDestroy(reset);

  async function fetchVariants(skipCache = false): Promise<Variant[]> {
    const res = await apiFetch({
      supabaseClient: null, // public endpoint
      routeName: RouteName.LEMMA_API_GET_LEMMA_AUDIO_VARIANTS_API,
      params: { target_language_code, lemma },
      // no-store: this list is publicly cacheable, so a read straight after
      // generating would otherwise be served the pre-generation empty list.
      options: { method: 'GET', cache: skipCache ? 'no-store' : 'default' },
    });
    return Array.isArray(res) ? res : [];
  }

  async function ensureVariants(
    n: number,
  ): Promise<{ variants: Variant[] | null; error: string | null }> {
    try {
      const res = await apiFetch({
        supabaseClient: supabaseClient,
        routeName: RouteName.LEMMA_API_ENSURE_LEMMA_AUDIO_API,
        params: { target_language_code, lemma },
        options: { method: 'POST' },
        searchParams: { n },
        timeoutMs: 90000, // 90s for audio generation (3 samples × ~10s each)
      });
      // The ensure response carries the full list. Re-reading the variants
      // endpoint here instead would hit a stale, publicly-cached empty list -
      // that GET is anonymous and browser-cacheable for 60s, so a read straight
      // after this write reports "no audio" for audio we just generated.
      // null (rather than []) means an older backend that doesn't send them yet.
      const variants = Array.isArray(res?.variants) ? res.variants : null;
      return { variants, error: null };
    } catch (e) {
      console.warn('LemmaAudioButton: failed to ensure audio', e);
      return { variants: null, error: generationErrorMessage(e) };
    }
  }

  function play(urls: string[]) {
    blockedUrls = [];
    isPlayingAudio = true;
    totalToPlay = urls.length;
    
    let playbackFailures = 0;
    let playbackError: Error | null = null;
    playbackHandle = playAudioSequence(urls, {
      onProgress: (current, total) => {
        progressCount = current;
      },
      onError: (err, index) => {
        // Without this the sequence advances silently, so a run of failed
        // loads looks identical to successful playback with no sound.
        playbackFailures += 1;
        playbackError = err;
        console.warn(`LemmaAudioButton: playback failed for variant ${index}`, err);
      },
      onComplete: () => {
        isPlayingAudio = false;
        playbackHandle = null;
        if (playbackFailures === urls.length) {
          if (needsAnotherClick(playbackError)) {
            blockedUrls = urls;
            errorMessage = 'The audio is ready: press again to play it.';
          } else {
            errorMessage = 'Audio failed to play.';
          }
        }
      },
      onCancel: () => {
        isPlayingAudio = false;
        playbackHandle = null;
      },
    });
  }

  async function loadUrls(): Promise<{ urls: string[]; error: string | null }> {
    const startedVersion = version;
    // 1) Get existing variants
    let variants = improved ?? (await fetchVariants());
    
    // 2) Ensure up to N exist if needed (best-effort, don't block playback on failure)
    const needed = LEMMA_AUDIO_SAMPLES - variants.length;
    if (needed > 0) {
      // Don't pay for a recording that is no longer wanted
      if (version !== startedVersion) return { urls: [], error: null };
      if (supabaseClient) {
        const { variants: ensured, error } = await ensureVariants(LEMMA_AUDIO_SAMPLES);
        if (version === startedVersion) improved = ensured;
        if (!error) {
          // Only reached against a backend too old to return the variants
          // itself; skip the cache so that fallback can't read the stale list.
          variants = ensured ?? (await fetchVariants(true));
        } else if (variants.length === 0) {
          return { urls: [], error };
        }
      } else if (variants.length === 0) {
        return { urls: [], error: 'Login required to generate audio.' };
      }
    } else if (supabaseClient && hasOldRecording(variants, LEMMA_AUDIO_SAMPLES)) {
      // Play what there is now. The better recording is for next time.
      if (version !== startedVersion) return { urls: [], error: null };
      void ensureVariants(LEMMA_AUDIO_SAMPLES).then((result) => {
        if (version === startedVersion) improved = result.variants;
      });
    }
    
    // 3) Build URLs
    const urls = variants.slice(0, LEMMA_AUDIO_SAMPLES).map((v) => resolveApiPath(v.url));
    if (!urls.length) {
      return { urls: [], error: 'No audio available.' };
    }
    return { urls: urls.length >= LEMMA_AUDIO_SAMPLES ? shuffle(urls) : urls, error: null };
  }

  async function handleClick() {
    if (!lemma || !target_language_code) return;
    errorMessage = null;
    if (blockedUrls.length) {
      play(blockedUrls);
      return;
    }
    progressCount = 0;
    totalToPlay = LEMMA_AUDIO_SAMPLES;
    isGeneratingAudio = true;
    
    const startedVersion = version;
    let result;
    try {
      result = await loadUrls();
    } catch (e) {
      console.warn('LemmaAudioButton error:', e);
      result = { urls: [], error: 'Failed to load audio.' };
    }
    if (version !== startedVersion) return;

    isGeneratingAudio = false;
    errorMessage = result.error;
    if (!errorMessage) play(result.urls);
  }
</script>

<button
  class="btn btn-outline-light btn-sm d-inline-flex align-items-center {className}"
  on:click|preventDefault={handleClick}
  disabled={isGeneratingAudio || isPlayingAudio}
  aria-label="Play pronunciations"
  title={errorMessage || "Play pronunciations"}
>
  {#if isGeneratingAudio}
    <LoadingSpinner size="sm" />
  {/if}
  <SpeakerHigh size={iconSize} />
  {#if isGeneratingAudio || isPlayingAudio}
    <span class="badge bg-success ms-2">{progressCount}/{totalToPlay}</span>
  {/if}
</button>
{#if errorMessage}
  <span class="text-warning small ms-2" role="alert">{errorMessage}</span>
{/if}

<style>
  .btn:disabled {
    opacity: 0.7;
  }
</style>
