import { describe, it, expect, vi, beforeEach, afterAll } from 'vitest';
import { get } from 'svelte/store';
import { SourcefileProcessingQueue, processingState } from '../processing-queue';

// Minimal mocks for global fetch and getApiUrl dependency side-effects inside class
const originalFetch = global.fetch;

describe('SourcefileProcessingQueue', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    // assign to global fetch for test
    // @ts-ignore
    global.fetch = vi.fn(async () => ({ ok: true, json: async () => ({ status: {
      has_text: true,
      has_translation: true,
      wordforms_count: 1,
      phrases_count: 1,
      incomplete_lemmas: [],
      incomplete_lemmas_count: 0
    } }) })) as unknown as typeof fetch;
  });

  it('returns true immediately when no steps are required', async () => {
    const q = new SourcefileProcessingQueue(
      null,
      'es',
      'dir',
      'file',
      'text'
    );
    const result = await q.processAll(1);
    expect(result).toBe(true);
  });

  // `answers` maps each word to its response; the other steps succeed
  function fakeServer(answers: Record<string, () => unknown>) {
    const tried: string[] = [];
    global.fetch = vi.fn(async (url: string) => {
      const word = Object.keys(answers).find((w) => decodeURIComponent(url).includes(`/${w}/`));
      if (word) {
        tried.push(word);
        return answers[word]();
      }
      const words = Object.keys(answers);
      return { ok: true, json: async () => ({ status: {
        has_text: true,
        has_translation: true,
        wordforms_count: 1,
        phrases_count: 1,
        incomplete_lemmas: words.map((lemma) => ({ lemma })),
        incomplete_lemmas_count: words.length
      } }) };
    }) as unknown as typeof fetch;
    return tried;
  }
  const works = () => ({ ok: true, json: async () => ({ success: true }) });
  const fails = (status = 500) => () => ({
    ok: false,
    status,
    json: async () => ({ error: 'Failed', reason: 'The AI service is busy.' })
  });
  const newQueue = () => new SourcefileProcessingQueue(null, 'es', 'dir', 'file', 'text');

  it('carries on after a word fails, and says which and why', async () => {
    const tried = fakeServer({ uno: works, dos: fails(), tres: works });
    expect(await newQueue().processAll(1)).toBe(false);
    expect(tried).toEqual(['uno', 'dos', 'tres']);
    const state = get(processingState);
    expect(state.failedWords).toEqual([{ word: 'dos', reason: 'The AI service is busy.' }]);
    expect(state.untriedWords).toBe(0);
    expect(state.error).toBeNull();
    expect(state.isProcessing).toBe(false);
    expect(state.processedSourcefileData).not.toBeNull();
  });

  it('stops when three words in a row fail, and counts the rest', async () => {
    const tried = fakeServer({ uno: fails(), dos: fails(), tres: fails(), cuatro: works, cinco: works });
    await newQueue().processAll(1);
    expect(tried).toEqual(['uno', 'dos', 'tres']);
    expect(get(processingState).failedWords).toHaveLength(3);
    expect(get(processingState).untriedWords).toBe(2);
  });

  it('stops at once when the reader has been logged out', async () => {
    vi.stubGlobal('window', { location: { pathname: '/text' } });
    const tried = fakeServer({ uno: fails(401), dos: works });
    await newQueue().processAll(1);
    expect(tried).toEqual(['uno']);
    expect(get(processingState).error).toContain('log in');
    vi.unstubAllGlobals();
  });

  it('stops when the reader leaves the page', async () => {
    const queue = newQueue();
    const tried = fakeServer({
      uno: () => {
        queue.abort();
        throw new DOMException('Aborted', 'AbortError');
      },
      dos: works
    });
    await queue.processAll(1);
    expect(tried).toEqual(['uno']);
    expect(get(processingState)).toMatchObject({
      failedWords: [],
      error: null,
      isProcessing: false,
      processedSourcefileData: null
    });
  });

  it("doesn't send a word if the reader leaves while we check their login", async () => {
    let checks = 0;
    const supabase = { auth: { getSession: async () => {
      // Two steps come before the word
      if (++checks === 3) queue.abort();
      return { data: { session: null } };
    } } };
    const queue = new SourcefileProcessingQueue(supabase as never, 'es', 'dir', 'file', 'text');
    const tried = fakeServer({ uno: works });
    expect(await queue.processAll(1)).toBe(false);
    expect(checks).toBe(3);
    expect(tried).toEqual([]);
  });

  it("doesn't show the reader technical detail", async () => {
    fakeServer({
      uno: () => ({ ok: true, json: async () => JSON.parse('<html>proxy') }),
      dos: () => ({
        ok: false,
        status: 502,
        json: async () => ({ error: 'KeyError: x', description: 'at line 5' })
      })
    });
    await newQueue().processAll(1);
    const [uno, dos] = get(processingState).failedWords;
    expect(uno.reason).toContain("couldn't be read");
    expect(dos.reason).toBe("The server couldn't complete it.");
  });

  it('hands nothing to the page if the reader leaves during the last request', async () => {
    fakeServer({ uno: works });
    const queue = newQueue();
    // @ts-expect-error private
    queue.getFullSourcefileData = async () => {
      queue.abort();
      return { stats: {} };
    };
    expect(await queue.processAll(1)).toBe(false);
    expect(get(processingState).processedSourcefileData).toBeNull();
  });
});

// Restore
afterAll(() => {
  // @ts-ignore
  global.fetch = originalFetch;
});


