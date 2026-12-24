/**
 * Audio sequence playback utilities.
 * Shared by LemmaAudioButton, SentenceAudioButton, and other audio playback components.
 */
import { ApiError } from '$lib/api';

/**
 * Fisher-Yates shuffle - returns a new shuffled array without modifying the original.
 */
export function shuffle<T>(arr: T[]): T[] {
  const a = [...arr];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

/** Whether any of the first `n` recordings, the ones that get played, could be replaced by a better one. */
export function hasOldRecording(variants: { current?: boolean }[], n: number): boolean {
  // `current` is missing from an older API
  return variants.slice(0, n).some((v) => v.current === false);
}

/** What to tell the reader when making a recording failed. */
export function generationErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Login required to generate audio.';
    // Written for the reader by the API, e.g. that the speech service is out of credit
    if (typeof error.body.message === 'string') return error.body.message;
  }
  return 'Failed to generate audio.';
}

/**
 * Whether the browser refused to play because the click was too long ago, as it can be when the
 * recording had to be made first. Another click works, if playing starts straight away.
 */
export function needsAnotherClick(error: Error | null): boolean {
  return error?.name === 'NotAllowedError';
}

export interface PlaybackCallbacks {
  onStart?: (total: number) => void;
  onProgress?: (current: number, total: number) => void;
  onComplete?: () => void;
  onCancel?: () => void;
  onError?: (error: Error, index: number) => void;
}

export interface PlaybackHandle {
  cancel: () => void;
}

/**
 * Plays a sequence of audio URLs one after another.
 * Returns a handle with a cancel() method to stop playback.
 * 
 * @param urls - Array of audio URLs to play sequentially
 * @param callbacks - Optional callbacks for playback events
 * @returns PlaybackHandle with cancel() method
 */
export function playAudioSequence(
  urls: string[],
  callbacks?: PlaybackCallbacks
): PlaybackHandle {
  if (!urls.length) {
    callbacks?.onComplete?.();
    return { cancel: () => {} };
  }

  // One element for them all: Safari gives permission to play sound to each element separately, so
  // it can refuse a second one that starts without a press of its own.
  const audio = new Audio();
  let cancelled = false;
  let index = 0;

  callbacks?.onStart?.(urls.length);

  const cleanup = () => {
    audio.onended = null;
    audio.onerror = null;
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
  };

  const playNext = () => {
    if (cancelled) {
      return;
    }

    if (index >= urls.length) {
      callbacks?.onProgress?.(urls.length, urls.length);
      cleanup();
      callbacks?.onComplete?.();
      return;
    }

    const currentIndex = index;
    index += 1;
    callbacks?.onProgress?.(index, urls.length);

    // A failed load fires onerror AND rejects play(), so both handoffs must be
    // guarded: otherwise one broken track advances the sequence twice, skipping
    // the next one and reporting more failures than there are tracks.
    let settled = false;
    const settle = (err?: Error) => {
      if (settled || cancelled) return;
      settled = true;
      if (err) callbacks?.onError?.(err, currentIndex);
      playNext();
    };

    audio.onended = () => settle();
    audio.onerror = () => settle(new Error('Audio playback failed'));
    audio.src = urls[currentIndex];
    audio.play().catch((err) => settle(err));
  };

  playNext();

  return {
    cancel: () => {
      cancelled = true;
      cleanup();
      callbacks?.onCancel?.();
    },
  };
}
