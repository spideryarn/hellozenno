import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { SupabaseClient } from '@supabase/supabase-js';

const goto = vi.hoisted(() => vi.fn());
const apiFetch = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({ goto }));
vi.mock('./api', () => ({ apiFetch }));
vi.mock('$app/paths', () => ({
	match: async (path: string) =>
		path.startsWith('/language/') || path.startsWith('/auth') ? { id: '/x', params: {} } : null
}));

import { redirectBasedOnProfile } from './navigation';

const client = {} as SupabaseClient;

describe('redirectBasedOnProfile', () => {
	beforeEach(() => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		goto.mockReset();
		apiFetch.mockReset().mockResolvedValue({ target_language_code: null });
	});

	it("goes to the reader's language when the profile has one", async () => {
		apiFetch.mockResolvedValue({ target_language_code: 'el' });
		await redirectBasedOnProfile(client, '/language/fr/lemmas');
		expect(goto.mock.calls).toEqual([['/language/el/sources']]);
	});

	it('goes back to where the reader was without one, or when the profile fails to load', async () => {
		await redirectBasedOnProfile(client, '/language/fr/lemmas');
		apiFetch.mockRejectedValue(new Error('down'));
		await redirectBasedOnProfile(client, '/language/fr/phrases');
		expect(goto.mock.calls).toEqual([['/language/fr/lemmas'], ['/language/fr/phrases']]);
	});

	it('goes to the profile page when the reader came from an address that is not a page', async () => {
		await redirectBasedOnProfile(client, '/no-such-page');
		expect(goto.mock.calls).toEqual([['/auth/profile']]);
	});
});
