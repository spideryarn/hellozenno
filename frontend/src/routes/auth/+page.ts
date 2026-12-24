import type { PageLoad } from './$types';
import { redirect } from '@sveltejs/kit';
import { match } from '$app/paths';

const AUTH_PATH = '/auth';
const DEFAULT_REDIRECT = '/auth/profile';

/**
 * Where to go after login: `next` if it is a page of this site, or else the profile page.
 * It is read the way a browser reads it, and passed on in that form.
 * "Login" on a 404 page puts that page's own address in `next`, and goto() rejects for a path that
 * is not a page, which would make a successful login look like a failed one.
 */
async function destinationAfterLogin(next: string | null, origin: string): Promise<string> {
    if (!next?.startsWith('/') || !URL.canParse(next, origin)) return DEFAULT_REDIRECT;
    const url = new URL(next, origin);
    // A path can itself start with '//', which would name another site when read on its own
    if (url.origin !== origin || url.pathname.startsWith('//') || url.pathname === AUTH_PATH) return DEFAULT_REDIRECT;
    try {
        if (!(await match(url))) return DEFAULT_REDIRECT;
    } catch {
        // A path that cannot be decoded, such as one with a stray %
        return DEFAULT_REDIRECT;
    }
    return url.pathname + url.search + url.hash;
}

export const load = (async ({ url, parent }) => {
    const { session } = await parent();
    const nextUrl = await destinationAfterLogin(url.searchParams.get('next'), url.origin);

    // If user is already logged in, redirect them
    if (session) redirect(303, nextUrl);

    return { session, nextUrl };
}) satisfies PageLoad;
