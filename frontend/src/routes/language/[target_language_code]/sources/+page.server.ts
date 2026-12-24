import type { PageServerLoad } from "./$types";
import { error } from "@sveltejs/kit";
import { get_language_name } from "$lib/utils";

export const load: PageServerLoad = async ({ params, fetch, url, depends, locals: { supabase } }) => {
    // Register dependency on the query parameters (specifically the sort parameter)
    depends('url:sort');
    
    const { target_language_code } = params;

    try {
        const languageName = await get_language_name(target_language_code, fetch);

        // Get list of sources directly from Supabase without sourcefile count
        // PERFORMANCE FIX: Removed the "file_count:sourcefile(count)" from the query
        // The previous query was causing a PostgreSQL statement timeout in production
        // because it was using LEFT JOIN LATERAL with json_agg for each sourcedir row
        // which becomes exponentially slower as the number of sourcedirs grows.
        // TODO: Either add pagination, implement a more efficient counting method,
        // or fall back to the backend API endpoint which has optimized counting.
        const { data: sourcedirs, error: sourcedirsError, count } = await supabase
            .from('sourcedir')
            .select(`
                id,
                path,
                slug,
                description,
                created_by_id,
                updated_at
            `, { count: 'exact' })
            .eq('target_language_code', target_language_code)
            .order('updated_at', { ascending: false })
            .order('id')
            .range(0, 99); // The grid's first page
        
        if (sourcedirsError) {
            throw new Error(`Failed to fetch sources: ${sourcedirsError.message}`);
        }
        
        // Set file_count to 0 since we're no longer fetching it
        const sources = (sourcedirs || []).map(source => ({
            ...source,
            file_count: 0 // Placeholder until we implement a better solution
        }));

        return {
            target_language_code,
            languageName,
            sources,
            total: count || 0
        };
    } catch (err) {
        console.error("Failed to load sources:", err);
        throw error(500, "Failed to load sources");
    }
};