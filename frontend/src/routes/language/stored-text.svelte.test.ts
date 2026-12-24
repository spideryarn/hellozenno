/** Text that somebody typed, imported or generated must be shown exactly as it is stored. */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { createClient } from '@supabase/supabase-js';
import { hideAll, type Instance } from 'tippy.js';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { LOGIN_NEEDED, processingState } from '$lib/processing-queue';
import EnhancedText from '$lib/components/EnhancedText.svelte';
import MetadataCard from '$lib/components/MetadataCard.svelte';
import SearchResults from '$lib/components/SearchResults.svelte';
import Lemmas from './[target_language_code]/lemmas/+page.svelte';
import Phrases from './[target_language_code]/phrases/+page.svelte';
import Search from './[target_language_code]/search/+page.svelte';
import Sentences from './[target_language_code]/sentences/+page.svelte';
import Sources from './[target_language_code]/sources/+page.svelte';
import Sourcedir from './[target_language_code]/source/[sourcedir_slug]/+page.svelte';
import SourcefileHeader from './[target_language_code]/source/[sourcedir_slug]/[sourcefile_slug]/components/SourcefileHeader.svelte';
import Wordforms from './[target_language_code]/wordforms/+page.svelte';

vi.mock('pdfjs-dist', () => ({ GlobalWorkerOptions: {} }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), invalidateAll: vi.fn() }));
vi.mock('$app/stores', async () => {
	const { readable } = await import('svelte/store');
	return {
		navigating: readable(null),
		page: readable({ url: new URL('http://localhost/language/el'), params: {}, data: {} })
	};
});

/** Different for each field, so that a missing one is noticed. Has what HTML and URLs treat specially. */
const text = (field: string) =>
	`Ο Ν'Άλφα & "café" &amp; ${field}/?#% <b class="markup">ώ</b>"><i class="markup">'><i class="markup">`;

const expectNoMarkup = (root: ParentNode = document) =>
	expect([...root.querySelectorAll('.markup')].map((e) => e.outerHTML)).toEqual([]);

const database = (row: object) =>
	createClient('http://database.test', 'key', {
		auth: { persistSession: false, autoRefreshToken: false },
		global: {
			fetch: async () => Response.json([row], { headers: { 'content-range': '0-0/1' } })
		}
	});

afterEach(() => {
	cleanup();
	hideAll({ duration: 0 });
	document.body.replaceChildren();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

const common = { language_name: text('language'), languageName: text('language'), total: 1 };
const dates = { updated_at: text('updated_at'), created_by_id: text('created_by_id') };

const lists = [
	{
		name: 'sources',
		page: Sources,
		rows: 'sources',
		row: { path: text('path'), slug: text('slug'), description: text('description') },
		shown: ['path'],
		tooltip: 'description',
		link: ['/language/el/source/', 'slug']
	},
	{
		name: 'sentences',
		page: Sentences,
		rows: 'sentences',
		row: {
			sentence: text('sentence'),
			translation: text('translation'),
			language_level: text('language_level'),
			slug: text('slug')
		},
		shown: ['sentence', 'translation', 'language_level'],
		link: ['/language/el/sentence/', 'slug'],
		asksToDelete: 'sentence'
	},
	{
		name: 'lemmas',
		page: Lemmas,
		rows: 'lemmas',
		row: {
			lemma: text('lemma'),
			translations: [text('translations')],
			part_of_speech: text('part_of_speech'),
			language_level: text('language_level'),
			etymology: text('etymology'),
			commonality: null
		},
		shown: ['lemma', 'translations', 'part_of_speech', 'language_level'],
		link: ['/language/el/lemma/', 'lemma'],
		asksToDelete: 'lemma'
	},
	{
		name: 'wordforms',
		page: Wordforms,
		rows: 'wordforms',
		row: {
			wordform: text('wordform'),
			translations: [text('translations')],
			part_of_speech: text('part_of_speech')
		},
		shown: ['wordform', 'translations', 'part_of_speech'],
		link: ['/language/el/wordform/', 'wordform'],
		asksToDelete: 'wordform'
	},
	{
		name: 'phrases',
		page: Phrases,
		rows: 'phrases',
		row: {
			canonical_form: text('canonical_form'),
			translations: [text('translations')],
			part_of_speech: text('part_of_speech'),
			language_level: text('language_level'),
			usage_notes: text('usage_notes'),
			slug: text('slug')
		},
		shown: ['canonical_form', 'translations', 'part_of_speech', 'language_level'],
		tooltip: 'usage_notes',
		link: ['/language/el/phrase/', 'slug'],
		asksToDelete: 'canonical_form'
	}
] as const;

describe('list pages', () => {
	it.each(lists)('$name', async (list) => {
		const row = { id: 1, ...list.row, ...dates };
		const data = {
			...common,
			target_language_code: 'el',
			[list.rows]: [row],
			supabase: database(row),
			session: { access_token: 'token' },
			user: { id: row.created_by_id }
		};
		render(list.page as never, { data } as never);

		const cells = await waitFor(() => {
			const found = [...document.querySelectorAll('tbody td:not([colspan])')];
			expect(found.length).toBeGreaterThan(1);
			return found;
		});
		expectNoMarkup();
		const cellTexts = cells.map((cell) => cell.textContent?.trim());
		for (const field of [...list.shown, 'updated_at', 'created_by_id']) {
			expect(cellTexts).toContain(text(field));
		}

		const [prefix, key] = list.link;
		const links = document.querySelectorAll('tbody a');
		expect(links).toHaveLength(cells.length);
		for (const link of links) {
			expect(link.getAttribute('href')).toBe(prefix + encodeURIComponent(text(key)));
		}
		if ('tooltip' in list) {
			expect(document.querySelector('tbody tr')).toHaveAttribute('title', text(list.tooltip));
		}
		if ('asksToDelete' in list) {
			const confirm = vi.fn(() => false);
			const rowClick = vi.fn();
			vi.stubGlobal('confirm', confirm);
			document.querySelector('tbody')!.addEventListener('click', rowClick);
			const deleteButton = screen.getByRole('button', { name: /^Delete/ });
			// False: the row's own link was not followed
			expect(await fireEvent.click(deleteButton.querySelector('svg')!)).toBe(false);
			expect(rowClick).not.toHaveBeenCalled();
			expect(confirm).toHaveBeenCalledExactlyOnceWith(
				expect.stringContaining(`"${text(list.asksToDelete)}"`)
			);

			const alert = vi.fn();
			const fetch = vi.fn(async (_url: string) => Response.json({}, { status: 500 }));
			vi.stubGlobal('alert', alert);
			vi.stubGlobal('fetch', fetch);
			confirm.mockReturnValue(true);
			await fireEvent.click(deleteButton);
			await waitFor(() => expect(alert).toHaveBeenCalled());
			const path = new URL(fetch.mock.calls[0]![0], 'http://localhost').pathname;
			expect(path.split('/')).toContain('el');
			expect(path.split('/')).toContain(encodeURIComponent(text(key)));
		}
	});

	it.each(lists.filter((list) => 'asksToDelete' in list))(
		"$name: no delete button for somebody else's",
		async (list) => {
			const row = { id: 1, ...list.row, ...dates };
			const data = {
				...common,
				target_language_code: 'el',
				[list.rows]: [row],
				supabase: database(row),
				session: { access_token: 'token' },
				user: { id: 'me' }
			};
			render(list.page as never, { data } as never);
			await waitFor(() =>
				expect(document.querySelector('tbody')?.textContent).toContain(text(list.shown[0]))
			);
			expect(screen.queryByRole('button', { name: /^Delete/ })).toBeNull();
		}
	);

	it('files in a folder', () => {
		const file = {
			id: 1,
			filename: '<b class="markup">ώ</b> & "a"',
			slug: text('slug'),
			sourcefile_type: text('type'),
			ai_generated: true,
			...dates
		};
		render(Sourcedir, {
			data: {
				...common,
				target_language_code: 'el',
				sourcedir: { path: text('path'), slug: 'folder', description: text('description') },
				sourcefiles: [file],
				supported_languages: [],
				metadata: {}
			}
		} as never);

		expectNoMarkup();
		expect(screen.getByText(file.filename)).toHaveAttribute(
			'href',
			`/language/el/source/folder/${encodeURIComponent(file.slug)}`
		);
		expect(screen.getByText(text('type'))).toBeInTheDocument();
		expect(screen.getByTitle('AI-generated content').querySelector('svg')).toBeInTheDocument();
	});
});

describe('search', () => {
	const match = (kind: string) => ({
		target_language_wordform: text(`${kind} wordform`),
		target_language_lemma: text(`${kind} lemma`),
		english: [text(`${kind} english`)],
		part_of_speech: text(`${kind} part_of_speech`),
		inflection_type: text(`${kind} inflection_type`)
	});
	const result = {
		status: 'multiple_matches',
		query: text('query'),
		target_language_code: 'el',
		target_language_name: text('language'),
		data: {
			target_language_results: {
				matches: [match('greek')],
				possible_misspellings: [text('misspelling')]
			},
			english_results: { matches: [match('english')], possible_misspellings: [] }
		}
	};

	it('results', () => {
		render(SearchResults, { results: result } as never);
		expectNoMarkup();
		expect(screen.getAllByRole('button').map((b) => b.textContent?.trim())).toEqual(
			['greek', 'english'].map(
				(kind) =>
					`${text(`${kind} wordform`)} (form of ${text(`${kind} lemma`)}) ` +
					`"${text(`${kind} english`)}" [${text(`${kind} part_of_speech`)}]`
			)
		);
		expect(screen.getByText(text('misspelling'))).toBeInTheDocument();
	});

	it('page', async () => {
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => Response.json(result))
		);
		render(Search, {
			data: {
				langCode: 'el',
				target_language_code: 'el',
				language_name: text('language'),
				langName: text('language'),
				query: text('query'),
				initialResult: result,
				session: { access_token: 'token' },
				supabase: database({})
			}
		} as never);
		await waitFor(() => expect(document.body.textContent).toContain(text('english wordform')));
		expectNoMarkup();
	});
});

describe('source text', () => {
	it('the details of a word', async () => {
		const answers = [
			{
				lemma: text('lemma'),
				translations: [text('translations')],
				inflection_type: text('inflection_type'),
				etymology: text('etymology')
			},
			{ lemma: text('lemma'), translation: text('translation') }
		];
		const word = text('word');
		const around = text('around');
		for (const answer of answers) {
			vi.stubGlobal(
				'fetch',
				vi.fn(async () => Response.json(answer))
			);
			const { container, unmount } = render(EnhancedText, {
				text: around + word + around,
				recognizedWords: [
					{
						word,
						start: around.length,
						end: around.length + word.length,
						lemma: word,
						translations: []
					}
				],
				target_language_code: 'el'
			});
			const link = container.querySelector<HTMLElement & { _tippy?: Instance }>('.word-link')!;
			expect(container.textContent?.replace(/\s+/g, ' ').split(around)).toHaveLength(3);
			await waitFor(() => expect(link._tippy).toBeDefined());
			link._tippy!.show();
			await waitFor(() =>
				expect(document.querySelector('.tippy-content h4')?.textContent).toBe(text('lemma'))
			);
			const tooltip = document.querySelector('.tippy-content h4')!.parentElement!;
			for (const value of Object.values(answer).flat()) {
				expect(tooltip.textContent).toContain(value);
			}
			expect(tooltip.textContent).toContain(`View details for '${word}'`);
			expectNoMarkup();
			unmount();
		}
	});

	it('links to where a text came from only if that is a web address', () => {
		const link = (url: string) => {
			cleanup();
			render(MetadataCard, { metadata: { url } } as never);
			return document.querySelector('.metadata-item a')?.getAttribute('href');
		};
		expect(link('https://example.test/ά?a=1&b=2')).toBe('https://example.test/ά?a=1&b=2');
		for (const url of [
			'javascript:void(0)',
			' JavaScript:void(0)',
			'java\nscript:void(0)',
			'data:text/html,x'
		]) {
			expect(link(url)).toBeUndefined();
			expect(document.body.textContent).toContain(url);
		}
	});

	it('a processing error', async () => {
		render(SourcefileHeader, {
			sourcefile: { filename: text('filename'), description: text('description'), metadata: {} },
			sourcedir: { path: text('path'), slug: 'folder' },
			metadata: {},
			navigation: {},
			target_language_code: 'el',
			sourcedir_slug: 'folder',
			sourcefile_slug: 'file',
			available_sourcedirs: [
				{ slug: text('other'), path: text('other'), display_name: text('other') }
			],
			data: {
				session: { access_token: 'token' },
				supabase: database({}),
				user: { id: 'me' },
				is_admin: true
			}
		} as never);
		processingState.update((state) => ({ ...state, error: text('error') }));
		await waitFor(() =>
			expect(document.querySelector('.error-message')?.textContent?.trim()).toBe(text('error'))
		);
		expectNoMarkup();

		// The one error with a link in it
		processingState.update((state) => ({ ...state, error: LOGIN_NEEDED }));
		const login = await screen.findByRole('link', { name: 'log in' });
		expect(login).toHaveAttribute('href', `/auth?next=${encodeURIComponent('/language/el')}`);
	});
});
