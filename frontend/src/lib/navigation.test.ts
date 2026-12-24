import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { SupabaseClient } from '@supabase/supabase-js';

const goto = vi.hoisted(() => vi.fn());
const apiFetch = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({ goto }));
vi.mock('./api', () => ({ apiFetch }));

import { redirectBasedOnProfile } from './navigation';

describe('redirectBasedOnProfile', () => {
	beforeEach(() => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		goto.mockReset();
	});

	it('goes on to the given page when the profile fails to load, and only tries once', async () => {
		apiFetch.mockRejectedValue(new Error('down'));
		goto.mockRejectedValue(new Error('navigation failed'));
		await expect(redirectBasedOnProfile({} as SupabaseClient, '/language/fr')).rejects.toThrow(
			'navigation failed'
		);
		expect(goto.mock.calls).toEqual([['/language/fr']]);
	});
});
