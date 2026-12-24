import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/svelte';

const invalidateAll = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({
	invalidateAll,
	goto: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn(),
	onNavigate: vi.fn()
}));
vi.mock('$app/stores', async () => {
	const { readable } = await import('svelte/store');
	const page = readable({ url: new URL('http://localhost/about'), params: {}, data: {} });
	return { page, navigating: readable(null) };
});

import Layout from './+layout.svelte';

describe('changes to the session in the browser', () => {
	const session = { access_token: 'a', user: { email: 'reader@example.test' } };
	let notify: (event: string, session: unknown) => void;
	const show = (current: unknown) => {
		const onAuthStateChange = (callback: typeof notify) => {
			notify = callback;
			return { data: { subscription: { unsubscribe() {} } } };
		};
		const supabase = { auth: { onAuthStateChange } };
		render(Layout, { data: { session: current, user: null, supabase } } as never);
	};
	beforeEach(() => invalidateAll.mockReset());

	it('ignores news of the session it already shows', () => {
		show(session);
		notify('INITIAL_SESSION', session);
		expect(invalidateAll).not.toHaveBeenCalled();
		notify('TOKEN_REFRESHED', { ...session, access_token: 'b' });
		expect(invalidateAll).toHaveBeenCalledTimes(1);
	});

	it('always reloads on a sign-out, which may overtake a login that is still loading', () => {
		show(null);
		notify('INITIAL_SESSION', null);
		expect(invalidateAll).not.toHaveBeenCalled();
		notify('SIGNED_OUT', null);
		expect(invalidateAll).toHaveBeenCalledTimes(1);
	});
});

describe('the profile menu', () => {
	const session = { access_token: 'a', user: { email: 'reader@example.test' } };

	it.each([
		[{ target_language_code: 'fr' }, ['My Language: French', '/language/fr/sources']],
		[{ target_language_code: null }, null],
		[null, null]
	])("links to the reader's language, if they have chosen one: %o", async (profile, link) => {
		render(Layout, { data: { session, user: null, supabase: null, profile } } as never);
		await fireEvent.click(screen.getByRole('button', { name: 'Profile' }));

		expect(screen.getByText('Edit Profile')).toBeVisible();
		const found = screen.queryByText(/^My Language/);
		expect(found && [found.textContent?.trim(), found.getAttribute('href')]).toEqual(link);
	});
});
