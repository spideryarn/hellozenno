import { redirect } from '@sveltejs/kit';
import { getLoginUrl } from '$lib/navigation';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ locals, url }) => {
    const { session, user } = locals;

    // Require authentication to access Learn page
    if (!session || !user) {
        throw redirect(307, getLoginUrl(url));
    }

    return {};
};
