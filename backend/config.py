from utils.types import LanguageLevel

# Language configuration
DEFAULT_LANGUAGE_LEVEL: LanguageLevel = "B1"  # CEFR level for language learning

# see lang_utils.py
# SUPPORTED_LANGUAGES = None  # None for all languages. gets re-sorted by language name
# ordered by total speakers: https://en.wikipedia.org/wiki/List_of_languages_by_total_number_of_speakers
SUPPORTED_LANGUAGES = set(
    [
        # English
        "zh",  # Chinese
        "hi",  # Hindi
        "es",  # Spanish
        "ar",  # Arabic
        "fr",  # French
        "bn",  # Bengali
        "pt",  # Portuguese
        # Russian
        "id",  # Indonesian
        "ur",  # Urdu
        "de",  # German
        "ja",  # Japanese
        # pcm for Nigerian Pidgin - doesn't have 2-digit code
        "mr",  # Marathi
        "vi",  # Vietnamese
        "te",  # Telugu
        "ha",  # Hausa
        "tr",  # Turkish
        "pa",  # Punjabi
        "sw",  # Swahili
        "tl",  # Tagalog
        "ta",  # Tamil
        "ko",  # Korean
        "th",  # Thai
        "it",  # Italian
        # ...
        "el",  # Greek
        "fi",  # Finnish
        "sv",  # Swedish
        "no",  # Norwegian
        "da",  # Danish
        "nl",  # Dutch
        "pl",  # Polish
        "hu",  # Hungarian
        "hr",  # Croatian
    ]
)

LANGUAGE_NAME_OVERRIDES = {
    # because Pycountry cumbersomely calls it "Modern Greek (1453-)"
    "el": "Greek (modern)",
    "pa": "Punjabi",
    "sw": "Swahili",
}

# Supported file extensions for source files
SOURCE_IMAGE_EXTENSIONS = {
    # ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".bmp",
}

# Add text extensions
TEXT_SOURCE_EXTENSIONS = {".txt", ".md"}

# Add audio extensions
AUDIO_SOURCE_EXTENSIONS = {".mp3"}

# Combine all extensions
SOURCE_EXTENSIONS = SOURCE_IMAGE_EXTENSIONS.copy()
SOURCE_EXTENSIONS.update(AUDIO_SOURCE_EXTENSIONS)
SOURCE_EXTENSIONS.update(TEXT_SOURCE_EXTENSIONS)

# Maximum file sizes (in bytes)
MAX_IMAGE_SIZE_UPLOAD_ALLOWED = 20 * 1024 * 1024  # 20MB
MAX_IMAGE_SIZE_FOR_STORAGE = 4 * 1024 * 1024  # 4MB

# Text-specific size limits
# ~10k words with formatting in any language should be under 1MB
MAX_TEXT_SIZE_UPLOAD_ALLOWED = 1 * 1024 * 1024  # 1MB

# Audio-specific size limits
# 60 min medium quality MP3 @ 128kbps = ~54MB
MAX_AUDIO_SIZE_UPLOAD_ALLOWED = 60 * 1024 * 1024  # 60MB
MAX_AUDIO_SIZE_FOR_STORAGE = MAX_AUDIO_SIZE_UPLOAD_ALLOWED  # Store full audio for now

# Valid sourcefile types
VALID_SOURCEFILE_TYPES = {
    "text",  # Direct text input
    "image",  # Uploaded images (OCR processed)
    "audio",  # Uploaded audio files
    "youtube_audio",  # YouTube video audio downloads
}

MAX_NUMBER_UPLOAD_FILES = 20  # Maximum number of files that can be uploaded at once

# Maximum length for slugs
SOURCEDIR_SLUG_MAX_LENGTH = 1024  # Characters allowed in URL slugs
SOURCEFILE_SLUG_MAX_LENGTH = 1024  # Characters allowed in URL slugs

# Maximum new words and phrases per processing run
DEFAULT_MAX_NEW_WORDS_PER_PROCESSING = 8
DEFAULT_MAX_NEW_PHRASES_PER_PROCESSING = 1

# Claude model used for all LLM calls (see docs/reference/CLAUDE_MODELS.md).
# Anthropic retires old models, at which point every call starts 404ing with no
# warning - Sonnet 4 was retired 2026-06-15 and broke us silently. Check the
# deprecations page before assuming a model is still callable.
CLAUDE_MODEL_NAME: str = "claude-sonnet-5-6"

# Database pool configuration
# These settings are used across all environments
DB_POOL_CONFIG = {
    # Slightly increase pool headroom to tolerate brief spikes while
    # audio generation runs in parallel (we keep DB windows short elsewhere)
    "max_connections": 14,
    "stale_timeout": 600,
    # Fail fast when the pool is exhausted: playhouse busy-retries ~10x/second
    # for the whole timeout, logging an ERROR each time, and we pay for the
    # serverless function time before the request fails anyway.
    # Overridable via the DB_POOL_TIMEOUT env var (see utils/db_connection.py).
    "timeout": 5,
    "autoconnect": True,
    "thread_safe": True,
}

# Segmentation and recognition defaults (can be overridden via environment vars)
# - These provide code-based defaults so we don't depend on Vercel env configuration.
# - Env overrides (if set) still take precedence, e.g. SEGMENTATION_TH, SEGMENTATION_DEFAULT.
SEGMENTATION_DEFAULT: str = "naive"  # Global default when no per-language override
SEGMENTATION_PER_LANG_DEFAULTS: dict[str, str] = {
    "th": "pythainlp",  # Prefer PyThaiNLP for Thai when ICU is unavailable
    # Add more language-specific defaults if needed, e.g. "zh": "jieba"
}

# Known-word fast path (Aho–Corasick) default. Env RECOGNITION_KNOWN_WORD_SEARCH overrides when provided.
RECOGNITION_KNOWN_WORD_SEARCH_DEFAULT: bool = True

# Thai tokenizer engine default for PyThaiNLP when no env PYTHAINLP_ENGINE is provided
PYTHAINLP_ENGINE_DEFAULT: str = "newmm"

# Text-to-speech, for both sentences and lemmas. The voices are ElevenLabs "Infinity" voices, which
# they say have no end date. Their "Default" voices, which we used before, stop working on
# 31 December 2026. ElevenLabs retires voices and models, so see docs/reference/AUDIO.md,
# "Checking against the real ElevenLabs".
ELEVENLABS_MODEL: str = "eleven_multilingual_v2"
# For the languages that ELEVENLABS_MODEL doesn't support, and Greek: see
# docs/reference/VOICE_ACCENTS.md, "Why eleven_v4 for Greek".
# ELEVENLABS_MODEL garbles Vietnamese, Thai, Telugu and Punjabi, for example, without any error.
ELEVENLABS_MODEL_FOR_OTHER_LANGUAGES: str = "eleven_v4"
ELEVENLABS_OTHER_LANGUAGES: set[str] = {
    "bn",
    "el",
    "ha",
    "hu",
    "mr",
    "no",
    "pa",
    "sw",
    "te",
    "th",
    "ur",
    "vi",
}
ELEVENLABS_VOICE_POOL: dict[str, str] = {
    "Alicia": "BFd5oBc2DDna33pSi4Gf",
    "Baxter": "jSuBIjxMKhqIfb0wCK1F",
    "Caleb": "AaOhDHYJ1XLZk74lXhdE",
    "Darian": "gOupLcAkjEnguROwi4oS",
    "Eddie": "l7kNoIfnJKPg7779LI2t",
    "Elara": "WQP7cQUF5aAS6Axh5yaa",
    "Eldrin": "6WwXjDDEMyNmFG95zycZ",
    "Elowen": "dvbL7qkNGZY1IqPGZAjM",
    "Finley": "fnYMz3F5gMEDGMWcH1ex",
    "Florence": "22N9cF8z0o7y23njdyaY",
    "Jade": "g7LVvkPWALzPxOQbF6OE",
    "Kaelen": "10NkTYmU7tSz3Kkl3Lex",
    "Lawrence": "ktkP7Nsj67dw2zcplQYt",
    "Maisie": "QtY3JBOUKEB5xzrRfOKc",
    "Sawyer": "8dEUmyPMdDdK91vboYih",
    "Talia": "OZ0L6eISlOejga3XjDFt",
    "Warren": "7QN34D2r3hCNwbOYIeK0",
    "Wyatt": "FrS6cKLB1wg4WYgPa9GW",
}

# Languages with voices of their own. Every one of these passed a check for a foreign accent: see
# docs/reference/VOICE_ACCENTS.md. The more there are, the less a learner gets used to just a few.
ELEVENLABS_VOICES_BY_LANGUAGE: dict[str, dict[str, str]] = {
    "el": {
        # Greek speakers. The first four are "Infinity" voices. For the others, ElevenLabs promises
        # two years' notice.
        "Dimitris": "oM0rTT4KZZcrSuEN0UnQ",
        "Katerina": "t7C9cEkpMwHG1IMZlJJ5",
        "Nikos": "QnPbsq4pmOZkrE4RQQCA",
        "Yiannis": "2KCRgZhHPaecTJfl6gAl",
        "Anna": "SXis7Zh2pKqhz6qTddlt",
        "Chrysa": "4hx4668A4ljDTKS4m5oV",
        "Elias": "LjADh1ECU2fAah7OCeE8",
        "Panos": "BbaKfkUxNfvcfAmNo76e",
        "Sophia": "7smwXrU3C1PfaspIIUZB",
        "Stavros": "3NIJOdpOh5ailCXf4Qmi",
        "Theos": "n0vzWypeCK1NlWPVwhOc",
        # The other six haven't been checked in Greek
        **{
            name: ELEVENLABS_VOICE_POOL[name]
            for name in (
                "Alicia",
                "Baxter",
                "Caleb",
                "Darian",
                "Eddie",
                "Elara",
                "Elowen",
                "Jade",
                "Lawrence",
                "Maisie",
                "Sawyer",
                "Talia",
            )
        },
    },
}

# Recordings in a voice or model we have replaced still play, but only to fill gaps. Listening to one
# gets a better one made for next time, but only while fewer than this many recordings of any kind
# were made in the past day, so that they don't use up the ElevenLabs allowance.
MAX_DAILY_RECORDINGS_WHEN_REPLACING: int = 20

# Number of distinct audio samples to store per lemma (server default)
LEMMA_AUDIO_SAMPLES: int = 3

# Number of distinct audio samples to store per sentence (server default)
SENTENCE_AUDIO_SAMPLES: int = 3
