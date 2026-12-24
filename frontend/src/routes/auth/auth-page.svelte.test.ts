import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';

const goto = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({ goto }));

import AuthPage from './+page.svelte';

const session = { access_token: 'token', expires_at: Math.floor(Date.now() / 1000) + 3600 };

describe('login and signup', () => {
	beforeEach(() => {
		// A reader who has a language of their own, in every shape the profile might arrive in
		const profile = { target_language_code: 'fr' };
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => Response.json({ success: true, profile, ...profile }))
		);
	});

	it.each([
		['Login', '/language/el/source/a-book/chapter-1/text'],
		['Login', '/'],
		['Sign Up', '/language/el/source/a-book/chapter-1/text']
	])('%s goes back to %s', async (heading, nextUrl) => {
		const auth = {
			getSession: async () => ({ data: { session } }),
			signInWithPassword: vi.fn(async () => ({ error: null })),
			signUp: vi.fn(async () => ({ error: null }))
		};
		render(AuthPage, { data: { nextUrl, session: null, supabase: { auth } } as never });

		const section = screen.getByRole('heading', { name: heading }).parentElement!;
		await fireEvent.input(within(section).getByLabelText('Email:'), {
			target: { value: 'reader@example.test' }
		});
		for (const field of within(section).getAllByLabelText(/Password:/)) {
			await fireEvent.input(field, { target: { value: 'not-a-real-one' } });
		}
		await fireEvent.submit(section.querySelector('form')!);

		await waitFor(() => expect(goto).toHaveBeenCalled());
		expect(goto.mock.calls).toEqual([[nextUrl]]);
		expect(fetch).not.toHaveBeenCalled();
		expect(auth.signInWithPassword).toHaveBeenCalledTimes(heading === 'Login' ? 1 : 0);
	});
});
