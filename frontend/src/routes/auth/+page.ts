import type { PageLoad } from './$types';
import { redirect } from '@sveltejs/kit';
import { match } from '$app/paths';

const AUTH_PATH = '/auth';
const DEFAULT_REDIRECT = '/auth/profile';

/**
 * Where to go after login: `next` if it is a page of this site, or else the profile page.
 * "Login" on a 404 page puts that page's own address in `next`, and goto() rejects for a path that
 * is not a page, which would make a successful login look like a failed one.
 */
async function destinationAfterLogin(next: string | null): Promise<string> {
    if (!next || !next.startsWith('/') || next.startsWith('//') || next === AUTH_PATH) return DEFAULT_REDIRECT;
    try {
        return (await match(next)) ? next : DEFAULT_REDIRECT;
    } catch {
        // A malformed address, such as a stray %
        return DEFAULT_REDIRECT;
    }
}

export const load = (async ({ url, parent }) => {
    const { session } = await parent();
    const nextUrl = await destinationAfterLogin(url.searchParams.get('next'));

    // If user is already logged in, redirect them
    if (session) redirect(303, nextUrl);

    return { session, nextUrl };
}) satisfies PageLoad;
