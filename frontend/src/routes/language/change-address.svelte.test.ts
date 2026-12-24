/** SvelteKit keeps a page's component when only a parameter in its address changes. */
import { goto } from '$app/navigation';
import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { createClient } from '@supabase/supabase-js';
import type { ComponentProps } from 'svelte';
import { expect, it, vi } from 'vitest';
import PageInLayout from './PageInLayout.test.svelte';
import Lemma from './[target_language_code]/lemma/[lemma]/+page.svelte';
import Lemmas from './[target_language_code]/lemmas/+page.svelte';
import Phrase from './[target_language_code]/phrase/[slug]/+page.svelte';
import Phrases from './[target_language_code]/phrases/+page.svelte';
import Search from './[target_language_code]/search/+page.svelte';
import Sentences from './[target_language_code]/sentences/+page.svelte';
import Wordform from './[target_language_code]/wordform/[wordform]/+page.svelte';
import Wordforms from './[target_language_code]/wordforms/+page.svelte';

const page = vi.hoisted(() => ({ set: (_value: object) => {} }));
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	invalidateAll: vi.fn()
}));
vi.mock('$app/stores', async () => {
	const { writable } = await import('svelte/store');
	const store = writable({});
	page.set = store.set;
	return { page: store };
});

const names: Record<string, string> = { el: 'Greek', fr: 'French' };

/** The database answers with a row for the language that the page asks about */
const supabase = createClient('http://database.test', 'key', {
	auth: { persistSession: false, autoRefreshToken: false },
	global: {
		fetch: async (url) => {
			const language = new URL(String(url)).searchParams.get('target_language_code')!.slice(3);
			return Response.json([row(language)], { headers: { 'content-range': '0-0/1' } });
		}
	}
});
const row = (code: string) => {
	const word = `word-${code}`;
	return {
		id: 1,
		slug: word,
		lemma: word,
		wordform: word,
		sentence: word,
		canonical_form: word,
		commonality: null
	};
};

type AnyPage = ComponentProps<typeof PageInLayout>['Page'];

function address(code: string, word: string) {
	const params = { target_language_code: code, word };
	const url = new URL(`http://localhost/language/${code}/${word}`);
	return { url, params, data: {} };
}

function props(Page: AnyPage, code: string, word: string) {
	const rows = [row(code)];
	const item = { ...row(code), lemma: word, canonical_form: word, translations: [] };
	return {
		Page,
		params: address(code, word).params,
		data: {
			target_language_code: code,
			language_name: names[code],
			...{ lemmas: rows, wordforms: rows, sentences: rows, phrases: rows, total: 1 },
			...{ lemmaResult: { lemma_metadata: item }, phrase: item },
			wordformData: {
				wordform_metadata: item,
				lemma_metadata: { ...item, is_complete: false }
			},
			supabase,
			session: { access_token: 'token' }
		}
	};
}

/** Opens a page, and gives a function that goes on to another address of the same page */
function open(Page: AnyPage, code: string, word: string) {
	page.set(address(code, word));
	const { rerender } = render(PageInLayout, props(Page, code, word));
	return (nextCode: string, nextWord: string, NextPage = Page) => {
		// First the data and then the address, both before anything is drawn, as SvelteKit does
		void rerender(props(NextPage, nextCode, nextWord));
		page.set(address(nextCode, nextWord));
	};
}

it.each<[string, AnyPage]>([
	['lemmas', Lemmas],
	['wordforms', Wordforms],
	['sentences', Sentences],
	['phrases', Phrases]
])('%s are in the new language', async (_, Page) => {
	const go = open(Page, 'el', '');
	await screen.findByText('word-el');
	go('fr', '');
	await screen.findByText('word-fr');
	expect(screen.queryByText('word-el')).toBeNull();
	expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('French');
	for (const link of document.querySelectorAll('tbody a')) {
		expect(link.getAttribute('href')).toContain('/language/fr/');
	}
});

it.each<[string, AnyPage]>([
	['lemma', Lemma],
	['phrase', Phrase]
])('a link from one %s to another shows the other', async (_, Page) => {
	const go = open(Page, 'el', 'first');
	expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('first');
	go('el', 'second');
	await waitFor(() =>
		expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('second')
	);
});

it('a link from a list to a word opens it once, so asks for its details once', async () => {
	// Never answers, so that the page does not reload
	const fetch = vi.fn((_url: string) => new Promise<Response>(() => {}));
	vi.stubGlobal('fetch', fetch);
	const go = open(Wordforms, 'el', '');
	await screen.findByText('word-el');
	go('el', 'first', Wordform);
	await screen.findByText('Loading complete lemma details...');
	await new Promise((resolve) => setTimeout(resolve, 100));
	expect(
		fetch.mock.calls.filter(([url]) => url.endsWith('/lemma/el/lemma/first/metadata'))
	).toHaveLength(1);
	vi.unstubAllGlobals();
});

it('a second search shows what the server found, and does not search again', async () => {
	const fetch = vi.fn(() => new Promise<Response>(() => {}));
	vi.stubGlobal('fetch', fetch);
	const url = (query: string) => `/language/el/search?q=${query}`;
	const show = (query: string) =>
		page.set({ ...address('el', ''), url: new URL(url(query), 'http://localhost') });
	const found = (query: string) => {
		const base = props(Search, 'el', ''); // the parameters stay the same, so the component does too
		const none = { matches: [], possible_misspellings: null };
		const english_results = { matches: [], possible_misspellings: [`like-${query}`] };
		const initialResult = {
			...{ status: 'multiple_matches', query, target_language_code: 'el' },
			data: { target_language_results: none, english_results }
		};
		return { ...base, data: { ...base.data, query, initialResult } };
	};
	window.history.replaceState(null, '', url('first'));
	show('first');
	const { rerender } = render(PageInLayout, found('first'));
	const box = screen.getByRole('textbox');
	expect(box).toHaveValue('first');
	expect(screen.getByText('like-first')).toHaveAttribute('href', url('like-first'));

	const finish: (() => void)[] = [];
	vi.mocked(goto).mockImplementation(() => new Promise((resolve) => finish.push(resolve)));
	const type = (value: string) => fireEvent.input(box, { target: { value } });
	const button = screen.getByRole('button', { name: 'Search' });
	await type('second ');
	expect(button).toHaveAttribute('href', url('second'));
	expect(await fireEvent.click(button)).toBe(false); // or the browser would follow the link as well
	await fireEvent.keyDown(box, { key: 'Enter' });
	expect(vi.mocked(goto).mock.calls).toEqual([[url('second')]]); // still going, so not again

	await type('other');
	await fireEvent.keyDown(box, { key: 'Enter' });
	await type('second');
	await fireEvent.keyDown(box, { key: 'Enter' });
	expect(goto).toHaveBeenCalledTimes(3);
	finish[0]();
	await new Promise((resolve) => setTimeout(resolve));
	expect(button).toHaveClass('disabled');
	finish[2]();
	await waitFor(() => expect(button).not.toHaveClass('disabled'));

	const arrive = async (query: string) => {
		void rerender(found(query));
		show(query);
		await screen.findByText(`like-${query}`);
	};
	await arrive('second');
	expect(screen.queryByText('like-first')).toBeNull();
	await type('slow');
	await fireEvent.click(button);
	await arrive('third'); // as a suggestion or the Back button would, overtaking the slow search
	expect(button).not.toHaveClass('disabled');
	expect(box).toHaveValue('third');
	await type('slow');
	await fireEvent.click(button);
	expect(goto).toHaveBeenCalledTimes(5);
	await fireEvent.input(box, { target: { value: 'half-typ' } });
	await arrive('fourth');
	expect(box).toHaveValue('half-typ');
	expect(fetch).not.toHaveBeenCalled();
	vi.unstubAllGlobals();
});
