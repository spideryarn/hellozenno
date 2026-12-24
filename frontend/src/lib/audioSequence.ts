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

/** What to tell the reader when making a recording failed. */
export function generationErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Login required to generate audio.';
    // Written for the reader by the API, e.g. that the speech service is out of credit
    if (typeof error.body.message === 'string') return error.body.message;
  }
  return 'Failed to generate audio.';
}

/** What to tell the reader when none of the recordings played. */
export function playbackErrorMessage(error: Error | null): string {
  // Browsers, Safari above all, can refuse to play a sound that starts long after the click, as it
  // does when the recording had to be made first. A second press works, as it's ready by then.
  return error?.name === 'NotAllowedError'
    ? 'The audio is ready: press again to play it.'
    : 'Audio failed to play.';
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
  let cancelled = false;
  let currentAudio: HTMLAudioElement | null = null;
  const audioElements: HTMLAudioElement[] = [];

  if (!urls.length) {
    callbacks?.onComplete?.();
    return { cancel: () => {} };
  }

  // Pre-create audio elements for preloading
  urls.forEach((url) => {
    const audio = new Audio(url);
    audio.preload = 'auto';
    audioElements.push(audio);
  });

  callbacks?.onStart?.(urls.length);

  let index = 0;

  const cleanup = () => {
    audioElements.forEach((audio) => {
      audio.onended = null;
      audio.onerror = null;
      audio.pause();
      audio.removeAttribute('src');
      audio.load();
    });
    currentAudio = null;
  };

  const playNext = () => {
    if (cancelled) {
      return;
    }

    if (index >= audioElements.length) {
      callbacks?.onProgress?.(urls.length, urls.length);
      cleanup();
      callbacks?.onComplete?.();
      return;
    }

    currentAudio = audioElements[index];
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

    currentAudio.onended = () => settle();
    currentAudio.onerror = () => settle(new Error('Audio playback failed'));
    currentAudio.play().catch((err) => settle(err));
  };

  playNext();

  return {
    cancel: () => {
      cancelled = true;
      if (currentAudio) {
        currentAudio.pause();
      }
      cleanup();
      callbacks?.onCancel?.();
    },
  };
}
