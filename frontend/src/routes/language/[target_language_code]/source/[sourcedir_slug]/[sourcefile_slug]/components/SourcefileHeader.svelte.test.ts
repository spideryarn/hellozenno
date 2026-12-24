import { afterEach, expect, test, vi } from 'vitest';
import { fireEvent, render, waitFor } from '@testing-library/svelte';
import SourcefileHeader from './SourcefileHeader.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', async () => {
  const { readable } = await import('svelte/store');
  return { page: readable({ url: new URL('http://localhost/text') }) };
});

afterEach(() => vi.unstubAllGlobals());

// One word works, then "dos" gets this answer
async function processWith(status: number, { clicks = 1, wordListFails = false } = {}) {
  let lists = 0;
  const fresh = { stats: { wordforms_count: 2, phrases_count: 0 } };
  vi.stubGlobal('fetch', async (url: string) => {
    if (url.includes('/dos/')) {
      return { ok: false, status, json: async () => ({ error: 'x', reason: 'It was busy.' }) };
    }
    if (!url.includes('status')) return { ok: true, json: async () => fresh };
    // The list is asked for before the first steps, and again after them
    if (++lists === 2 && wordListFails) return { ok: false, status: 500 };
    const words = [{ lemma: 'uno' }, { lemma: 'dos' }];
    return { ok: true, json: async () => ({ status: {
      has_text: true,
      has_translation: true,
      incomplete_lemmas: words,
      incomplete_lemmas_count: words.length
    } }) };
  });
  const updated = vi.fn();
  document.addEventListener('processingComplete', updated, { once: true });

  const { getByText, container } = render(SourcefileHeader, {
    props: {
      sourcefile: {
        filename: 'a.txt',
        sourcefile_type: 'text',
        text_target: 'uno dos',
        text_english: 'one two'
      } as never,
      metadata: {} as never,
      navigation: {} as never,
      stats: { wordforms_count: 2, phrases_count: 0 } as never,
      target_language_code: 'es',
      sourcedir_slug: 'dir',
      sourcefile_slug: 'file',
      data: { session: {}, supabase: null }
    }
  });
  const button = getByText('Process this text');
  for (let i = 0; i < clicks; i++) await fireEvent.click(button);
  await waitFor(() => expect(updated).toHaveBeenCalled());
  await new Promise((resolve) => setTimeout(resolve, 50));
  return { container, lists };
}

test('lists the word that failed, and still updates the page', async () => {
  const { container } = await processWith(500);
  expect(container.textContent).toContain('dos: It was busy.');
  expect(container.textContent).not.toContain('Successfully');
});

test('still updates the page when the reader has been logged out', async () => {
  const { container } = await processWith(401);
  expect(container.textContent).toContain('log in');
  expect(container.textContent).not.toContain('Successfully');
});

test("doesn't run the queued clicks once the reader has been logged out", async () => {
  const { lists } = await processWith(401, { clicks: 3 });
  expect(lists).toBe(2);
});

test("doesn't claim success when the list of words couldn't be fetched", async () => {
  const { container } = await processWith(500, { wordListFails: true });
  expect(container.textContent).toContain("couldn't get the list of words");
  expect(container.textContent).not.toContain('Successfully');
});
