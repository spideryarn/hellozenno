"""Drop the columns that 038, 045 and 047 were meant to drop, but silently left behind.

- phrase.difficulty_level (038): replaced by phrase.language_level
- lemmaaudio.voice_name (045): now in lemmaaudio.metadata. It is NOT NULL and the app no longer
  sets it, so lemma audio couldn't be saved while it existed.
- sentence.audio_data (047): replaced by the sentenceaudio table

This deletes whatever those columns still hold. Any that are already gone are skipped.
"""


def migrate(migrator, database, *, fake=False):
    # Stop, rather than lose a voice name that isn't in the metadata
    migrator.sql(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema()
                AND table_name = 'lemmaaudio' AND column_name = 'voice_name'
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
    """Do nothing: 038, 045 and 047 add these columns back when they are rolled back."""
