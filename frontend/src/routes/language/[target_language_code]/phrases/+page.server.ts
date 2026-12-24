import { error } from "@sveltejs/kit";
import type { PageServerLoad } from "./$types";
import { get_language_name } from "$lib/utils";
import { supabaseDataProvider } from '$lib/datagrid/providers/supabase';

export const load: PageServerLoad = async ({ params, locals }) => {
    const { target_language_code } = params;

    try {
        // Get language name for the title
        const language_name = await get_language_name(target_language_code);

        const provider = supabaseDataProvider({
            table: 'phrase',
            selectableColumns: 'id,canonical_form,part_of_speech,translations,updated_at,usage_notes,slug,language_level,created_by_id',
            client: locals.supabase
        });

        const { rows: phrases, total } = await provider({
            page: 1,
            pageSize: 100,
            sortField: 'updated_at',
            sortDir: 'desc',
            queryModifier: (query) => query.eq('target_language_code', target_language_code)
        });

        return {
            target_language_code,
            language_name,
            phrases,
            total
        };
    } catch (err) {
        console.error("Error loading phrases:", err);
        throw error(500, "Failed to load phrases data");
    }
};
