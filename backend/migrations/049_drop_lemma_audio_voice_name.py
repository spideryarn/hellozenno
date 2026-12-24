"""Drop lemmaaudio.voice_name, which 045 was meant to drop but silently left behind.

It is NOT NULL and the app no longer sets it, so no lemma audio could be saved while it existed.
The voice's name is in lemmaaudio.metadata instead. Does nothing if the column is already gone.
"""


def migrate(migrator, database, *, fake=False):
    # Give up, rather than hold up the live app while waiting for its queries to finish
    migrator.sql("SET LOCAL lock_timeout = '10s'")
    migrator.sql("LOCK TABLE lemmaaudio IN ACCESS EXCLUSIVE MODE")
    # Stop, rather than lose a voice name that isn't in the metadata
    migrator.sql("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_attribute
                WHERE attrelid = 'lemmaaudio'::regclass
                AND attname = 'voice_name' AND NOT attisdropped
            ) THEN
                IF EXISTS (
                    SELECT 1 FROM lemmaaudio
                    WHERE metadata->>'voice_name' IS DISTINCT FROM voice_name
                ) THEN
                    RAISE EXCEPTION
                        'lemmaaudio.voice_name differs from metadata in some rows: not dropping it';
                END IF;
            END IF;
        END $$;
        """)
    migrator.sql("ALTER TABLE lemmaaudio DROP COLUMN IF EXISTS voice_name")


def rollback(migrator, database, *, fake=False):
    """Do nothing: the app can't save lemma audio while the column exists."""
