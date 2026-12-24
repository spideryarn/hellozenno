/** SvelteKit keeps a page's component when only a parameter in its address changes. */
import { render, screen, waitFor } from '@testing-library/svelte';
import { createClient } from '@supabase/supabase-js';
import type { ComponentProps } from 'svelte';
import { expect, it, vi } from 'vitest';
import PageInLayout from './PageInLayout.test.svelte';
import Lemma from './[target_language_code]/lemma/[lemma]/+page.svelte';
import Lemmas from './[target_language_code]/lemmas/+page.svelte';
import Phrase from './[target_language_code]/phrase/[slug]/+page.svelte';
import Phrases from './[target_language_code]/phrases/+page.svelte';
import Sentences from './[target_language_code]/sentences/+page.svelte';
import Wordforms from './[target_language_code]/wordforms/+page.svelte';

const page = vi.hoisted(() => ({ set: (_value: object) => {} }));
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
		data: {
			target_language_code: code,
			language_name: names[code],
			...{ lemmas: rows, wordforms: rows, sentences: rows, phrases: rows, total: 1 },
			...{ lemmaResult: { lemma_metadata: item }, phrase: item },
			supabase,
			session: null
		}
	};
}

/** Opens a page, and gives a function that goes on to another address of the same page */
function open(Page: AnyPage, code: string, word: string) {
	page.set(address(code, word));
	const { rerender } = render(PageInLayout, props(Page, code, word));
	return (nextCode: string, nextWord: string) => {
		// First the data and then the address, both before anything is drawn, as SvelteKit does
		void rerender(props(Page, nextCode, nextWord));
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
