import type { PageServerLoad } from './$types';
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
    if (!next?.startsWith('/')) return DEFAULT_REDIRECT;
    let url: URL;
    try {
        url = new URL(next, origin);
        decodeURI(url.pathname); // Throws for a stray %, which SvelteKit could not route
    } catch {
        return DEFAULT_REDIRECT;
    }
    // A path can itself start with '//', which would name another site when read on its own
    if (url.origin !== origin || url.pathname.startsWith('//') || url.pathname === AUTH_PATH) return DEFAULT_REDIRECT;
    if (!(await match(url))) return DEFAULT_REDIRECT;
    return url.pathname + url.search + url.hash;
}

// On the server, because a browser with an open tab can still hold a session that has since been
// rejected. It would send the reader back to a page that sends them here again.
export const load: PageServerLoad = async ({ url, locals: { session, user } }) => {
    const nextUrl = await destinationAfterLogin(url.searchParams.get('next'), url.origin);

    // If user is already logged in, redirect them
    if (session && user) redirect(303, nextUrl);

    return { nextUrl };
};
