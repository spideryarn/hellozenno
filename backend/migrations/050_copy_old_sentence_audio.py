"""Copy old recordings from sentence.audio_data, which the app no longer reads, to sentenceaudio.

Only for sentences that have no recording there, so running it again adds nothing. It leaves
sentence.audio_data as it is, and does nothing if that column is already gone.

Leaves out the languages that ElevenLabs' older models don't support, as they garble them: a learner
is better off with no recording than a wrong one.
"""


def migrate(migrator, database, *, fake=False):
    # We never stored which voice it was. "unknown" counts as one voice, so a sentence still gets
    # others, up to the usual number.
    migrator.sql("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_attribute
                WHERE attrelid = 'sentence'::regclass
                AND attname = 'audio_data' AND NOT attisdropped
            ) THEN
                INSERT INTO sentenceaudio
                    (created_at, updated_at, sentence_id, provider, audio_data, metadata)
                SELECT
                    now(), now(), sentence.id, 'elevenlabs', sentence.audio_data,
                    '{"provider": "elevenlabs", "voice_name": "unknown",
                      "copied_from": "sentence.audio_data"}'
                FROM sentence
                WHERE octet_length(sentence.audio_data) > 0
                AND sentence.target_language_code NOT IN (
                    'bn', 'ha', 'hu', 'mr', 'no', 'pa', 'sw', 'te', 'th', 'ur', 'vi'
                )
                AND NOT EXISTS (
                    SELECT 1 FROM sentenceaudio WHERE sentence_id = sentence.id
                );
            END IF;
        END $$;
        """)


def rollback(migrator, database, *, fake=False):
    """Do nothing: the copies do no harm, and may be the only ones left."""
