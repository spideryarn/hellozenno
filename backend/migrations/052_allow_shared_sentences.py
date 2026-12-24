"""Let different texts contain the same sentence, as 048 meant to.

048 dropped two unique indexes by names they never had, and IF EXISTS hid it. Its partial unique
indexes, which stay, still keep a sentence unique within each file or folder, and among those that
belong to neither.
"""

PARTIAL_INDEXES = (
    "sentence_text_lang_manual",
    "sentence_text_lang_sourcefile",
    "sentence_text_lang_sourcedir",
    "sentence_slug_lang_manual",
    "sentence_slug_lang_sourcefile",
    "sentence_slug_lang_sourcedir",
)
OLD_INDEXES = (
    "sentence_sentence_language_code",
    "sentence_slug_language_code_idx",
    # The same as the first, in databases imported from the old SQLite one
    "idx_17604_sentence_sentence_language_code",
)


def migrate(migrator, database, *, fake=False):
    # Give up, rather than hold up the live app
    migrator.sql("SET LOCAL statement_timeout = '5s'")
    for name in OLD_INDEXES:
        migrator.sql(f'DROP INDEX IF EXISTS "{name}"')
    # Pages find a sentence by its address, which the partial indexes can't help with
    migrator.sql(
        "CREATE INDEX sentence_slug_lang_idx ON sentence (slug, target_language_code)"
    )
    # Stop if any other index would still prevent it
    migrator.sql(f"""
        DO $$
        DECLARE
            leftover text;
        BEGIN
            SELECT string_agg(DISTINCT c.relname, ', ') INTO leftover
            FROM pg_index i
            JOIN pg_class c ON c.oid = i.indexrelid
            JOIN pg_attribute a ON a.attrelid = i.indrelid
                AND a.attnum = ANY ((i.indkey::int2[])[0:i.indnkeyatts - 1])
            WHERE i.indrelid = 'sentence'::regclass
                AND i.indisunique AND c.relname NOT IN {PARTIAL_INDEXES}
                AND a.attname IN ('sentence', 'slug');
            IF leftover IS NOT NULL THEN
                RAISE EXCEPTION 'Sentences still have to be unique, because of: %%', leftover;
            END IF;
        END $$;
        """)


def rollback(migrator, database, *, fake=False):
    """Fails, changing nothing, if two rows of a language share a text or an address by now.

    They would have to be merged or deleted first, by hand: each has its own recordings.
    """
    migrator.sql("SET LOCAL statement_timeout = '5s'")
    migrator.sql("DROP INDEX sentence_slug_lang_idx")
    migrator.sql(
        "CREATE UNIQUE INDEX sentence_sentence_language_code "
        "ON sentence (sentence, target_language_code)"
    )
    migrator.sql(
        "CREATE UNIQUE INDEX sentence_slug_language_code_idx "
        "ON sentence (slug, target_language_code)"
    )
