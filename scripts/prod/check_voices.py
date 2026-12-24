#!/usr/bin/env python3
"""Makes a one-word recording in each of our voices, with production's ElevenLabs account.

    python scripts/prod/check_voices.py

Costs about 100 characters of credit. Uses the key in .env.prod, and no database.
"""

import os
import sys
from pathlib import Path

# So that env_config reads .env.prod
os.environ["USE_LOCAL_TO_PROD"] = "1"
BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from config import ELEVENLABS_VOICE_POOL
from utils.audio_utils import ensure_audio_data

failed = 0
for voice in ELEVENLABS_VOICE_POOL:
    try:
        audio = ensure_audio_data(
            "γεια", "el", voice_name=voice, voice_settings={"stability": 0.92}
        )
        works = audio[:3] == b"ID3" or audio[:1] == b"\xff"
        print(f"{'ok    ' if works else 'FAILED'}  {voice}: {len(audio)} bytes")
    except Exception as error:
        works = False
        print(f"FAILED  {voice}: {error}")
    failed += not works

print(f"\n{len(ELEVENLABS_VOICE_POOL) - failed} of {len(ELEVENLABS_VOICE_POOL)} voices work")
sys.exit(1 if failed else 0)
