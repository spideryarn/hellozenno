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
let ensure: { status: number; body: unknown };
let play: Mock<(src: string) => Promise<void>>;

beforeEach(() => {
  play = vi.fn();
  requests = [];
  vi.stubGlobal('fetch', async (url: string) => {
    requests.push(url);
    const { status, body } = url.includes('/audio/ensure') ? ensure : { status: 200, body: [] };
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
    const message = "The speech service couldn't make this recording (quota_exceeded).";
    ensure = { status: 502, body: { error: 'Audio generation failed', message } };
    await press();
    expect((await screen.findByRole('alert')).textContent).toBe(message);
    expect(play).not.toHaveBeenCalled();
  });

  test("doesn't play a recording that arrives after the text has changed", async () => {
    ensure = { status: 200, body: { variants: VARIANTS } };
    play.mockResolvedValue(undefined);
    const { rerender } = await press();
    await rerender({ lemma: 'νερό', sentenceSlug: 'nero' });
    expect(screen.getByRole('button')).toHaveProperty('disabled', false);
    await vi.waitFor(() => expect(requests.some((url) => url.includes('/ensure'))).toBe(true));
    await new Promise((resolve) => setTimeout(resolve, 50));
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
