<script lang="ts">
  import { onDestroy } from 'svelte';
  import SpeakerHigh from 'phosphor-svelte/lib/SpeakerHigh';
  import LoadingSpinner from './LoadingSpinner.svelte';
  import { apiFetch, getApiUrl, resolveApiPath } from '$lib/api';
  import { RouteName } from '$lib/generated/routes';
  import type { SupabaseClient } from '@supabase/supabase-js';
  import { SENTENCE_AUDIO_SAMPLES } from '$lib/config';
  import {
    generationErrorMessage,
    hasOldRecording,
    needsAnotherClick,
    playAudioSequence,
    shuffle,
    type PlaybackHandle,
  } from '$lib/audioSequence';

  export let target_language_code: string;
  export let sentenceId: string | number | undefined = undefined;
  export let sentenceSlug: string;
  export let hasAudio: boolean | undefined = undefined;
  export let supabaseClient: SupabaseClient | null = null;
  export let className: string = '';
  export let iconSize: number = 18;

  let isGeneratingAudio = false;
  let isPlayingAudio = false;
  let progressCount = 0;
  let variantCountDisplay = SENTENCE_AUDIO_SAMPLES;
  let resolvedSentenceId: string | null = null;
  let playbackHandle: PlaybackHandle | null = null;
  let errorMessage: string | null = null;

  // Recordings the browser refused to play. The next click plays them without fetching anything
  // first, or it could refuse again.
  let blockedUrls: string[] = [];

  // Changes when the button is given other text or removed, so that a recording still being made
  // for the old text isn't played
  let version = 0;
  // The list since a better recording was made, as the public one is cached for a while
  let improved: { url: string; current?: boolean }[] | null = null;
  function reset() {
    version += 1;
    playbackHandle?.cancel();
    blockedUrls = [];
    improved = null;
    errorMessage = null;
    isGeneratingAudio = false;
  }
  $: target_language_code, sentenceSlug, reset();
  onDestroy(reset);

  async function ensureSentenceInfo(): Promise<{ id: string; has_audio: boolean } | null> {
    // Use provided id/hasAudio if available
    if ((sentenceId !== undefined && sentenceId !== null) && (hasAudio !== undefined && hasAudio !== null)) {
      return { id: String(sentenceId), has_audio: Boolean(hasAudio) };
    }

    // Fetch sentence by slug to obtain id and has_audio
    try {
      const data = await apiFetch({
        supabaseClient: null, // public endpoint
        routeName: RouteName.SENTENCE_API_GET_SENTENCE_BY_SLUG_API,
        params: { target_language_code, slug: sentenceSlug },
        options: { method: 'GET' },
      });
      const id = String(data?.sentence?.id ?? '');
      const has_audio = Boolean(data?.sentence?.has_audio);
      if (!id) return null;
      resolvedSentenceId = id;
      return { id, has_audio };
    } catch (e) {
      console.warn('SentenceAudioButton: failed to fetch sentence info', e);
      return null;
    }
  }

  async function ensureVariants(
    slug: string,
  ): Promise<{ variants: { url: string; current?: boolean }[] | null; error: string | null }> {
    if (!supabaseClient) {
      return { variants: null, error: 'Login required to generate audio.' };
    }
    try {
      const res = await apiFetch({
        supabaseClient,
        routeName: RouteName.SENTENCE_API_ENSURE_SENTENCE_AUDIO_API,
        params: { target_language_code, slug },
        options: { method: 'POST' },
        searchParams: { n: SENTENCE_AUDIO_SAMPLES },
        timeoutMs: 90000, // 90s for audio generation
      });
      // The ensure response carries the full list. Re-reading the variants
      // endpoint here instead would hit a stale, publicly-cached empty list -
      // that GET is anonymous and browser-cacheable for 60s, so a read straight
      // after this write reports "no audio" for audio we just generated.
      // null (rather than []) means an older backend that doesn't send them yet.
      const variants = Array.isArray(res?.variants) ? res.variants : null;
      return { variants, error: null };
    } catch (e) {
      console.warn('SentenceAudioButton: failed to ensure audio', e);
      return { variants: null, error: generationErrorMessage(e) };
    }
  }

  function buildVariantUrls(
    sentence_id: string,
    variants: { url: string }[],
  ): string[] {
    return variants
      .slice(0, SENTENCE_AUDIO_SAMPLES)
      .map((v) => v.url ? resolveApiPath(v.url) : getApiUrl(RouteName.SENTENCE_API_GET_SENTENCE_AUDIO_API, {
        target_language_code,
        sentence_id,
      }));
  }

  function play(urls: string[]) {
    blockedUrls = [];
    isPlayingAudio = true;
    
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
        console.warn(`SentenceAudioButton: playback failed for variant ${index}`, err);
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
    const info = await ensureSentenceInfo();
    if (!info) {
      return { urls: [], error: 'Failed to load audio.' };
    }

    const { id } = info;

    let variants = improved ?? await apiFetch({
      supabaseClient: null,
      routeName: RouteName.SENTENCE_API_GET_SENTENCE_AUDIO_VARIANTS_API,
      params: { target_language_code, sentence_id: id },
      options: { method: 'GET' },
    });

    // The variants list is the authority. has_audio only means "at least one
    // row exists", so letting it veto generation both left users staring at
    // "No audio available." when the list was empty, and stopped a
    // one-variant sentence ever reaching the full set.
    const variantsSoFar = Array.isArray(variants) ? variants.length : 0;
    if (variantsSoFar < SENTENCE_AUDIO_SAMPLES) {
      // Don't pay for a recording that is no longer wanted
      if (version !== startedVersion) return { urls: [], error: null };
      const { variants: ensured, error } = await ensureVariants(sentenceSlug);
      if (version === startedVersion) improved = ensured;
      if (!error) {
        // Only reached against a backend too old to return the variants
        // itself; no-store keeps that fallback off the stale cached list.
        variants = ensured ?? (await apiFetch({
          supabaseClient: null,
          routeName: RouteName.SENTENCE_API_GET_SENTENCE_AUDIO_VARIANTS_API,
          params: { target_language_code, sentence_id: id },
          options: { method: 'GET', cache: 'no-store' },
        }));
      } else if (!Array.isArray(variants) || variants.length === 0) {
        // Only error if we have no variants to play at all
        return { urls: [], error };
      }
      // Otherwise proceed with existing variants (best-effort, don't block playback)
    } else if (supabaseClient && hasOldRecording(variants ?? [], SENTENCE_AUDIO_SAMPLES)) {
      // Play what there is now. The better recording is for next time.
      if (version !== startedVersion) return { urls: [], error: null };
      void ensureVariants(sentenceSlug).then((result) => {
        if (version === startedVersion) improved = result.variants;
      });
    }

    const variantList = Array.isArray(variants) ? variants : [];
    if (!variantList.length) {
      console.warn('SentenceAudioButton: no audio variants available');
      return { urls: [], error: 'No audio available.' };
    }

    const urls = buildVariantUrls(id, variantList);
    variantCountDisplay = Math.min(urls.length, SENTENCE_AUDIO_SAMPLES);
    return { urls: urls.length >= SENTENCE_AUDIO_SAMPLES ? shuffle(urls) : urls, error: null };
  }

  async function handleClick() {
    if (!target_language_code || !sentenceSlug) return;
    errorMessage = null;
    if (blockedUrls.length) {
      play(blockedUrls);
      return;
    }
    isGeneratingAudio = true;
    progressCount = 0;
    
    const startedVersion = version;
    let result;
    try {
      result = await loadUrls();
    } catch (e) {
      console.warn('SentenceAudioButton error:', e);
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
  on:click|preventDefault|stopPropagation={handleClick}
  disabled={isGeneratingAudio || isPlayingAudio}
  aria-label="Play sentence"
  title={errorMessage || "Play sentence"}
>
  {#if isGeneratingAudio}
    <LoadingSpinner size="sm" />
  {/if}
  <SpeakerHigh size={iconSize} />
  {#if isGeneratingAudio || isPlayingAudio}
    <span class="badge bg-success ms-2">{progressCount}/{variantCountDisplay}</span>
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
