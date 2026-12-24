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
async function processWith(status: number) {
  const fresh = { stats: { wordforms_count: 2, phrases_count: 0 } };
  vi.stubGlobal('fetch', async (url: string) => {
    if (url.includes('/dos/')) {
      return { ok: false, status, json: async () => ({ error: 'x', description: 'It was busy.' }) };
    }
    if (!url.includes('status')) return { ok: true, json: async () => fresh };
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
  await fireEvent.click(getByText('Process this text'));
  await waitFor(() => expect(updated).toHaveBeenCalled());
  return container;
}

test('lists the word that failed, and still updates the page', async () => {
  const container = await processWith(500);
  expect(container.textContent).toContain('dos: It was busy.');
  expect(container.textContent).not.toContain('Successfully');
});

test('still updates the page when the reader has been logged out', async () => {
  const container = await processWith(401);
  expect(container.textContent).toContain('log in');
  expect(container.textContent).not.toContain('Successfully');
});
