"""Copy old recordings from sentence.audio_data, which the app no longer reads, to sentenceaudio.

Only for sentences that have no recording there, so running it again adds nothing. It leaves
sentence.audio_data as it is, and does nothing if that column is already gone.

Leaves out the languages that ElevenLabs' older models don't support, as they garble them: a learner
is better off with no recording than a wrong one.

Also leaves out 136 of production's recordings, by sentence ID. On 24 December 2026 we ran speech
recognition on the 1,986 it would otherwise copy. For these, what was heard would sound different from
the sentence, e.g. "διαβάσει" for "διαβάζει". Some may be fine, but nobody has listened. Sentences
edited since then are left out too, as the recording may say the old text.
"""


def migrate(migrator, database, *, fake=False):
    # We don't reliably know which voice it was. "unknown" counts as one voice, so a sentence still gets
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
                AND sentence.updated_at < '2026-12-24 13:39'
                AND sentence.id NOT IN (
                    42, 148, 221, 222, 260, 263, 264, 274, 284, 289, 304, 305, 306, 319,
                    332, 352, 357, 362, 402, 403, 407, 413, 437, 482, 550, 614, 638, 639,
                    658, 667, 679, 692, 694, 714, 715, 773, 795, 809, 816, 834, 851, 853,
                    856, 859, 872, 873, 887, 890, 908, 921, 985, 989, 1030, 1068, 1079,
                    1086, 1087, 1094, 1103, 1106, 1119, 1147, 1281, 1292, 1293, 1301,
                    1317, 1319, 1345, 1346, 1356, 1363, 1368, 1386, 1394, 1401, 1482,
                    1490, 1509, 1534, 1536, 1590, 1601, 1640, 1641, 1709, 1712, 1725,
                    1750, 1755, 1808, 1812, 1841, 1843, 1851, 1860, 2424, 2572, 2678,
                    2930, 3000, 3007, 3017, 3026, 3780, 5381, 5522, 5531, 6479, 6627,
                    6717, 6748, 6753, 6760, 6761, 6762, 6763, 6772, 6781, 6782, 6790,
                    7378, 7897, 14368, 17713, 17754, 17909, 18725, 18933, 18951, 19065,
                    20396, 20458, 20577, 20595, 20617
                )
                AND NOT EXISTS (
                    SELECT 1 FROM sentenceaudio WHERE sentence_id = sentence.id
                );
            END IF;
        END $$;
        """)


def rollback(migrator, database, *, fake=False):
    """Do nothing: the copies do no harm, and may be the only ones left."""
