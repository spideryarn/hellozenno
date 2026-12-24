import { afterEach, beforeEach, describe, expect, test, vi, type Mock } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import type { SupabaseClient } from '@supabase/supabase-js';
import { API_BASE_URL } from '$lib/config';
import LemmaAudioButton from './LemmaAudioButton.svelte';
import SentenceAudioButton from './SentenceAudioButton.svelte';

const supabaseClient = {
  auth: { getSession: async () => ({ data: { session: { access_token: 'token' } } }) }
} as unknown as SupabaseClient;

const VARIANTS = [1, 2, 3].map((id) => ({ id, url: `/audio?variant_id=${id}` }));

let requests: string[];
let saved: unknown[];
let ensure: { status: number; body: unknown };
let ensureDelay: Promise<void>;
let play: Mock<(src: string) => Promise<void>>;

beforeEach(() => {
  play = vi.fn();
  requests = [];
  saved = [];
  ensureDelay = Promise.resolve();
  vi.stubGlobal('fetch', async (url: string) => {
    requests.push(url);
    if (url.includes('/audio/ensure')) await ensureDelay;
    const { status, body } = url.includes('/audio/ensure') ? ensure : { status: 200, body: saved };
    return new Response(JSON.stringify(body), {
      status,
      headers: { 'content-type': 'application/json' }
    });
  });
  // jsdom can't play audio
  vi.stubGlobal(
    'Audio',
    class {
      onended: (() => void) | null = null;
      src = '';
      play() {
        return play(this.src).then(() => this.onended?.());
      }
      pause() {}
      load() {}
      removeAttribute() {}
    }
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe.each([
  ['word', LemmaAudioButton, { lemma: 'γεια' }],
  ['sentence', SentenceAudioButton, { sentenceSlug: 'geia', sentenceId: 1, hasAudio: false }]
])('%s button', (_name, component, props) => {
  const press = async () => {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const view = render(component as any, {
      props: { target_language_code: 'el', supabaseClient, ...props }
    });
    await fireEvent.click(screen.getByRole('button'));
    return view;
  };

  test('plays the recordings that were just made', async () => {
    ensure = { status: 200, body: { variants: VARIANTS } };
    play.mockResolvedValue(undefined);
    await press();
    await vi.waitFor(() => expect(play).toHaveBeenCalledTimes(3));
    // On the API's own domain: the frontend's has no /api in production
    expect(play.mock.calls.flat().sort()).toEqual(VARIANTS.map((v) => API_BASE_URL + v.url));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  test('says why the speech service refused', async () => {
    const message = "New audio isn't available at the moment.";
    ensure = { status: 502, body: { error: 'Audio generation failed', message } };
    await press();
    expect((await screen.findByRole('alert')).textContent).toBe(message);
    expect(play).not.toHaveBeenCalled();
  });

  const settle = () => new Promise((resolve) => setTimeout(resolve, 50));
  const ensured = () => requests.some((url) => url.includes('/audio/ensure'));

  test('plays old recordings at once, and asks for a better one', async () => {
    saved = VARIANTS.map((v) => ({ ...v, current: v.id === 1 }));
    ensureDelay = new Promise(() => {}); // it never answers
    play.mockResolvedValue(undefined);
    await press();
    await vi.waitFor(() => expect(play).toHaveBeenCalledTimes(3));
    expect(ensured()).toBe(true);
  });

  test('plays the better recording next time, whatever the cached list says', async () => {
    saved = VARIANTS.map((v) => ({ ...v, current: false }));
    const better = { id: 4, url: '/audio?variant_id=4', current: true };
    ensure = { status: 200, body: { variants: [better, ...saved] } };
    play.mockResolvedValue(undefined);
    await press();
    await vi.waitFor(() => expect(play).toHaveBeenCalledTimes(3));
    await settle();
    expect(play.mock.calls.flat()).not.toContain(API_BASE_URL + better.url);
    play.mockClear();
    await fireEvent.click(screen.getByRole('button'));
    await vi.waitFor(() => expect(play).toHaveBeenCalledTimes(3));
    expect(play.mock.calls.flat()).toContain(API_BASE_URL + better.url);
  });

  test("doesn't wait for a second recording when the first press filled the gaps", async () => {
    saved = [{ ...VARIANTS[0], current: false }];
    const good = [2, 3].map((id) => ({ ...VARIANTS[id - 1], current: true }));
    ensure = { status: 200, body: { variants: [...good, ...saved] } };
    play.mockResolvedValue(undefined);
    await press();
    await vi.waitFor(() => expect(play).toHaveBeenCalledTimes(3));
    await vi.waitFor(() => expect(screen.getByRole('button')).toHaveProperty('disabled', false));
    play.mockClear();
    ensureDelay = new Promise(() => {}); // it never answers
    await settle();
    await fireEvent.click(screen.getByRole('button'));
    await vi.waitFor(() => expect(play).toHaveBeenCalledTimes(3));
  });

  test("doesn't replace an old recording once the text has changed", async () => {
    saved = VARIANTS.map((v) => ({ ...v, current: false }));
    const { rerender } = await press();
    await rerender({ lemma: 'νερό', sentenceSlug: 'nero' });
    await settle();
    expect(requests.length).toBeGreaterThan(0);
    expect(ensured()).toBe(false);
  });

  test("doesn't ask for more when there are enough good ones", async () => {
    const old = { id: 4, url: '/audio?variant_id=4', current: false };
    saved = [...VARIANTS.map((v) => ({ ...v, current: true })), old];
    play.mockResolvedValue(undefined);
    await press();
    await vi.waitFor(() => expect(play).toHaveBeenCalledTimes(3));
    expect(play.mock.calls.flat()).not.toContain(API_BASE_URL + old.url);
    expect(ensured()).toBe(false);
  });

  test("doesn't make a recording once the text has changed", async () => {
    ensure = { status: 200, body: { variants: VARIANTS } };
    const { rerender } = await press();
    await rerender({ lemma: 'νερό', sentenceSlug: 'nero' });
    await settle();
    expect(requests.length).toBeGreaterThan(0);
    expect(ensured()).toBe(false);
  });

  test("doesn't play a recording that arrives after the text has changed", async () => {
    let finish = () => {};
    ensureDelay = new Promise((resolve) => (finish = resolve));
    ensure = { status: 200, body: { variants: VARIANTS } };
    play.mockResolvedValue(undefined);
    const { rerender } = await press();
    await vi.waitFor(() => expect(ensured()).toBe(true));
    await rerender({ lemma: 'νερό', sentenceSlug: 'nero' });
    expect(screen.getByRole('button')).toHaveProperty('disabled', false);
    finish();
    await settle();
    expect(play).not.toHaveBeenCalled();
  });

  test('asks for a login only when that is the problem', async () => {
    ensure = { status: 401, body: { error: 'Unauthorized' } };
    await press();
    expect((await screen.findByRole('alert')).textContent).toContain('Login required');
  });

  test('asks for another press when the browser refuses to play so long after the click', async () => {
    ensure = { status: 200, body: { variants: VARIANTS } };
    play.mockRejectedValue(new DOMException('blocked', 'NotAllowedError'));
    await press();
    expect((await screen.findByRole('alert')).textContent).toContain('press again');

    // The second press must play in the click itself, or the browser could refuse again
    const before = requests.length;
    play.mockClear();
    play.mockResolvedValue(undefined);
    await vi.waitFor(() => expect(screen.getByRole('button')).toHaveProperty('disabled', false));
    screen.getByRole('button').click();
    expect(play).toHaveBeenCalledTimes(1);
    await vi.waitFor(() => expect(play).toHaveBeenCalledTimes(3));
    expect(requests.length).toBe(before);
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
