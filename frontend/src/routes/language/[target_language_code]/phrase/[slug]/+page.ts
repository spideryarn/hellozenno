import { error, isHttpError } from "@sveltejs/kit";
import type { PageLoad } from "./$types";
import { getApiUrl } from "$lib/api";
import { RouteName } from "$lib/generated/routes";

export const load: PageLoad = async ({ params, fetch, parent }) => {
    // Use target_language_code for API calls, mapping from the route parameter
    const { target_language_code, slug } = params;

    // This is a universal load, so it also runs during SSR. Forward the access
    // token there too: without it a logged-in user's SSR request looks
    // anonymous to the CDN and can be served the shared cached copy of a phrase
    // they just edited.
    const { session } = await parent();
    const headers = new Headers();
    if (session?.access_token) {
        headers.set('Authorization', `Bearer ${session.access_token}`);
    }

    try {
        // Use the typed API utility for better type safety and refactoring support
        const url = getApiUrl(RouteName.PHRASE_API_GET_PHRASE_METADATA_API, {
            target_language_code,
            slug,
        });

        const response = await fetch(url, { headers });

        if (!response.ok) {
            const errorData = await response.json();
            throw error(
                response.status,
                errorData.description ||
                    `Failed to load phrase with slug "${slug}"`,
            );
        }

        const phraseData = await response.json();

        return {
            phrase: phraseData,
            target_language_code,
            session,
        };
    } catch (err) {
        if (isHttpError(err)) throw err;
        console.error("Error in load function:", err);
        throw error(500, "Failed to load phrase data");
    }
};
