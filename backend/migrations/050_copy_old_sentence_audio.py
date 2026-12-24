"""Copy old recordings from sentence.audio_data, which the app no longer reads, to sentenceaudio.

Only for sentences that have no recording there, so running it again adds nothing. It leaves
sentence.audio_data as it is, and does nothing if that column is already gone.

Leaves out the languages that ElevenLabs' older models don't support, as they garble them: a learner
is better off with no recording than a wrong one.

Also leaves out 55 of production's recordings, by sentence ID. In December 2026 we transcribed the
1,986 it would otherwise copy with two speech recognition models. In these, neither model heard quite
what the sentence says, e.g. "διαβάσει" for "διαβάζει". No other rows can appear, as the app no longer
writes to sentence.audio_data.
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
                AND sentence.id NOT IN (
                    260, 263, 289, 305, 306, 319, 332, 352, 402, 403, 407, 437, 482, 638,
                    639, 658, 692, 694, 714, 773, 795, 809, 816, 834, 856, 859, 873, 887,
                    908, 985, 1086, 1087, 1106, 1119, 1281, 1292, 1293, 1368, 1509, 1536,
                    1559, 1601, 1750, 2424, 2572, 2930, 3000, 6627, 6772, 6782, 7378,
                    7897, 17713, 17909, 18725
                )
                AND NOT EXISTS (
                    SELECT 1 FROM sentenceaudio WHERE sentence_id = sentence.id
                );
            END IF;
        END $$;
        """)


def rollback(migrator, database, *, fake=False):
    """Do nothing: the copies do no harm, and may be the only ones left."""
