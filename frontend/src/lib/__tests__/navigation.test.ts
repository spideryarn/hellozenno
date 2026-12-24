import { describe, expect, it } from 'vitest';
import { getPageUrl } from '../navigation';

// Every page of the site, as a pattern: [slug] matches one part of an address
const pages = Object.keys(import.meta.glob('/src/routes/**/+page.svelte')).map((file) => {
	const route = file.replace('/src/routes', '').replace('/+page.svelte', '');
	return new RegExp(`^${route.replace(/\[[^\]]+\]/g, '[^/?#]+')}$`);
});

const params = {
	target_language_code: 'el',
	sourcedir_slug: 'folder',
	sourcefile_slug: 'file',
	slug: 'a-slug',
	wordform: 'και/ή?',
	lemma: '50% #1'
};

describe('links to one thing', () => {
	it.each([
		['wordform', '/language/el/wordform/και/ή?'],
		['lemma', '/language/el/lemma/50% #1'],
		['phrase', '/language/el/phrase/a-slug'],
		['sentence', '/language/el/sentence/a-slug'],
		['sourcedir', '/language/el/source/folder'],
		['sourcefile_text', '/language/el/source/folder/file/text']
	] as const)('%s leads to a page that exists', (page, readable) => {
		const url = getPageUrl(page, params);

		expect(decodeURIComponent(url)).toBe(readable);
		expect(pages.some((pattern) => pattern.test(url))).toBe(true);
	});
});
