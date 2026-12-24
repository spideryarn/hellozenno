"""Drop the columns that 038, 045 and 047 were meant to drop, but silently left behind.

- phrase.difficulty_level (038): replaced by phrase.language_level
- lemmaaudio.voice_name (045): now in lemmaaudio.metadata. It is NOT NULL and the app no longer
  sets it, so lemma audio couldn't be saved while it existed.
- sentence.audio_data (047): replaced by the sentenceaudio table

This deletes whatever those columns still hold. Any that are already gone are skipped.
"""


def migrate(migrator, database, *, fake=False):
    # Give up, rather than hold up the live app while waiting for its queries to finish
    migrator.sql("SET LOCAL lock_timeout = '10s'")
    migrator.sql("LOCK TABLE lemmaaudio, phrase, sentence IN ACCESS EXCLUSIVE MODE")
    # Stop, rather than lose a voice name that isn't in the metadata
    migrator.sql(
        """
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
        """
    )
    migrator.sql("ALTER TABLE lemmaaudio DROP COLUMN IF EXISTS voice_name")
    migrator.sql("ALTER TABLE phrase DROP COLUMN IF EXISTS difficulty_level")
    migrator.sql("ALTER TABLE sentence DROP COLUMN IF EXISTS audio_data")


def rollback(migrator, database, *, fake=False):
    """Do nothing: the app doesn't use these columns, and their contents can't be restored."""
