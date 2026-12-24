"""Limit Supabase's Data API to reading the five tables that the website reads itself.

Its two roles are `anon` and, for logged-in users, `authenticated`. In production their grants were
set to this by hand in December 2026, just before this was written, so there only the row-level
security is new. Our API connects as the tables' owner, which none of this applies to.
"""

WEBSITE_READS = ("lemma", "wordform", "sentence", "phrase", "sourcedir")


def migrate(migrator, database, *, fake=False):
    # Give up, rather than hold up the live app. Each table stays locked until the end, so this
    # limits the whole block, not just the wait for each lock
    migrator.sql("SET LOCAL statement_timeout = '5s'")
    migrator.sql(f"""
        DO $$
        DECLARE
            name text;
        BEGIN
            FOR name IN SELECT tablename FROM pg_tables WHERE schemaname = 'public'
                ORDER BY tablename LOOP
                EXECUTE format('ALTER TABLE public.%%I ENABLE ROW LEVEL SECURITY', name);
            END LOOP;

            FOREACH name IN ARRAY '{{{",".join(WEBSITE_READS)}}}'::text[] LOOP
                EXECUTE format('CREATE POLICY public_read ON public.%%I FOR SELECT USING (true)', name);
            END LOOP;

            -- Plain Postgres, as in CI, doesn't have Supabase's roles
            IF to_regrole('anon') IS NOT NULL AND to_regrole('authenticated') IS NOT NULL THEN
                REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, anon, authenticated;
                REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, anon, authenticated;
                GRANT SELECT ON {", ".join(f"public.{name}" for name in WEBSITE_READS)}
                    TO anon, authenticated;
                -- The same for tables that later migrations add
                ALTER DEFAULT PRIVILEGES IN SCHEMA public
                    REVOKE ALL ON TABLES FROM anon, authenticated;
                ALTER DEFAULT PRIVILEGES IN SCHEMA public
                    REVOKE ALL ON SEQUENCES FROM anon, authenticated;
            END IF;
        END $$;
        """)


def rollback(migrator, database, *, fake=False):
    """Stop using row-level security on the tables the website reads, but leave the rest closed."""
    migrator.sql("SET LOCAL statement_timeout = '5s'")
    migrator.sql(f"""
        DO $$
        DECLARE
            name text;
        BEGIN
            FOREACH name IN ARRAY '{{{",".join(WEBSITE_READS)}}}'::text[] LOOP
                EXECUTE format('DROP POLICY public_read ON public.%%I', name);
                EXECUTE format('ALTER TABLE public.%%I DISABLE ROW LEVEL SECURITY', name);
            END LOOP;
        END $$;
        """)
