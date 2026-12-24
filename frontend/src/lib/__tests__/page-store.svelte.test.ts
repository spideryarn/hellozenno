import { flushSync } from 'svelte';
import { render, screen } from '@testing-library/svelte';
import { expect, it, vi } from 'vitest';
import PageStoreFixture from './PageStoreFixture.svelte';

// Kit replaces each property of `page` on navigation, as signals, which is what $state does here.
const state = vi.hoisted(() => ({ page: undefined as unknown as Record<string, unknown> }));
vi.mock('$app/state', () => {
	const page = $state<Record<string, unknown>>({
		url: new URL('https://site.test/language/el/lemmas'),
		data: { language_name: 'Greek' }
	});
	state.page = page;
	return { page };
});

it('re-runs `$:` statements in legacy components after a client-side navigation', () => {
	render(PageStoreFixture);
	expect(screen.getByTestId('path')).toHaveTextContent(
		'/auth?next=%2Flanguage%2Fel%2Flemmas Greek'
	);

	flushSync(() => {
		state.page.url = new URL('https://site.test/language/fr/lemmas');
		state.page.data = { language_name: 'French' };
	});
	expect(screen.getByTestId('path')).toHaveTextContent(
		'/auth?next=%2Flanguage%2Ffr%2Flemmas French'
	);
});
