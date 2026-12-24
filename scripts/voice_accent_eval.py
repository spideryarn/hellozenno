#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["requests", "numpy", "onnxruntime"]
# ///
"""Does a voice speak Greek with a foreign accent? See docs/reference/VOICE_ACCENTS.md first.

An AI model listens blind and in random order. Every run also plays it recordings with a known
answer, and gives no result if it gets those wrong. Each command prints what it would cost and
stops, unless you pass --spend. Greek only: another language needs its own
known recordings. Needs ffmpeg, and OPENAI_API_KEY and ELEVENLABS_API_KEY in the environment.

  uv run scripts/voice_accent_eval.py make DIR --model eleven_v4 --voice Katerina=t7C9cEkpMwHG1IMZlJJ5
  uv run scripts/voice_accent_eval.py judge DIR
  uv run scripts/voice_accent_eval.py compare DIR Katerina-eleven_v4 Alicia-eleven_v4

DIR holds one recording per voice and sentence, named <label>__<sentence>.mp3.
"""

import argparse
import base64
import glob
import json
import os
import random
import re
import subprocess
import sys
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

import numpy as np
import onnxruntime
import requests

JUDGE = "gpt-6.3-astra"
# Dollars per million tokens, to report the cost
PRICE_IN, PRICE_OUT = 8, 40
# ElevenLabs: $6 for 30,000 credits, at one per character or less
PRICE_CHARACTER = 6 / 30_000
CACHE = Path.home() / ".cache" / "hellozenno-voice-accents"
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
# Native speakers, CC BY 4.0. Fetched when needed, never kept in this repo.
FLEURS = "https://datasets-server.huggingface.co/rows?dataset=google/fleurs&config=el_gr&split=validation"

# Few pauses, as they change the rhythm being judged
SENTENCES = {
    "s1": "Ο γέρος αγόρασε χαρτί και φρέσκο ψωμί από το χωριό.",
    "s2": "Έχεις χρόνο να πάμε στην αγορά με τον μπαμπά;",
    "s3": "Πίνω τσάι με τζίντζερ και τρώω ντομάτες με αγγούρι.",
    "s4": "Πού πήγες χθες; Εγώ έμεινα σπίτι και διάβασα.",
    "s5": "Χθες το βράδυ γύρισα αργά στο σπίτι. Εσύ, τι ώρα έφτασες στη Θεσσαλονίκη;",
}
# Phonemes for the known recordings, from espeak-ng. "native" is right. "consonant" and "stress"
# plant one kind of mistake in the same native voice. "english" is the nearest an English
# speaker's own sounds come to it, for a voice that only knows English.
PHONEMES = {
    "s1": {
        "native": "o jˈeros aɣˈorasˌe xartˈi ke frˈesko psomˈi apˌo to xˌoriˈo.",
        "consonant": "o jˈeros aɣˈorasˌe kartˈi ke frˈesko psomˈi apˌo to kˌoriˈo.",
        "stress": "o jˈeros aɣˈorasˌe xˈarti ke frˈesko psomˈi apˌo to xˌoriˈo.",
        "english": "oʊ jˈeɪɹoʊs əɡˈoʊɹəsˌeɪ kəɹtˈiː keɪ fɹˈeɪskoʊ psəmˈiː əpˌoʊ toʊ kˌoʊɹɪˈoʊ.",
    },
    "s5": {
        "native": "xθˈes to vrˈaði jˈiris arɣˈa sto spˈiti. esˈi, tˈi ˈora ˈeftasˌes sti θˌessalonˈici;",
        "consonant": "xθˈes to vrˈaði jˈiris arɡˈa sto spˈiti. esˈi, tˈi ˈora ˈeftasˌes sti θˌessalonˈici;",
        "stress": "xθˈes to vrˈaði jˈiris arɣˈa sto spitˈi. esˈi, tˈi ˈora ˈeftasˌes sti θˌessalonˈici;",
        "english": "kθˈeɪs toʊ vɹˈɑːðiː jˈiːɹɪs əɹɡˈɑː stoʊ spˈiːtɪ. ɛsˈiː, tˈiː ˈoʊɹə ˈeɪftəsˌeɪs stiː θˌeɪssələnˈiːkɪ;",
    },
}
CUES = (
    "γ/χ/δ/θ, ρ (normally a light tap), unaspirated π/τ/κ, τσ/τζ, μπ/ντ/γκ (with or without a "
    "nasal), clear undiphthongised vowels, word stress, rhythm, and intonation"
)
# Writing down the sounds first matters: without it, judges described the sentence they were
# shown rather than the recording
SCORE_PROMPT = """You are a phonetician and a native speaker of standard Greek. You will hear one recording of this Greek sentence being read aloud:

"{text}"

The speaker may be a person or a computer voice, and the sound quality has been deliberately reduced. Ignore both of those, and whether the voice is pleasant or expressive. Judge ONLY the accent: does the speaker sound like someone who grew up speaking Greek, or like a foreigner? Some recordings are native and some are not; do not assume either.

Listen for {cues}.

First work out exactly what you hear as narrow IPA, sound by sound, without correcting it towards what the sentence should sound like. Then compare that with how an Athenian would say it. Then answer with JSON only:
{{"heard_ipa": "<what was actually said>", "why": "<at most 25 words: the specific sounds you actually heard that decided it>", "nativeness": <0-100>}}

nativeness: 100 = certainly native; 75 = probably native, tiny doubts; 50 = cannot tell; 25 = clearly foreign accent; 0 = very heavy foreign accent."""
PAIR_PROMPT = """You are a phonetician and a native speaker of standard Greek. You will hear two recordings, A then B, of this Greek sentence:

"{text}"

The speakers may be people or computer voices. Sound quality, voice, age, sex, speed and expressiveness don't matter. Judge ONLY the accent: which reading sounds more like someone who grew up speaking Greek? The difference may be tiny: one may have slightly foreign sounds, vowels, stress, rhythm or intonation, or a mispronounced word. Listen for {cues}.

First work out exactly what you hear in each as narrow IPA, without correcting it, and compare them sound by sound. Then answer with JSON only:
{{"why": "<at most 25 words: the sounds that differ in nativeness, or none>", "more_native": "A" or "B"}}"""

spent = 0.0


def key(name: str) -> str:
    return os.environ.get(name) or sys.exit(f"Set {name}")


def download(url: str, path: Path) -> Path:
    if not path.exists():
        response = requests.get(url, timeout=300)
        response.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
    return path


def level(source: Path) -> bytes:
    """Same bandwidth, loudness and format for all, so quality can't give away where one is from."""
    return subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-map_metadata",
            "-1",
            "-ac",
            "1",
        ]
        + ["-af", "highpass=100,lowpass=7000,loudnorm=I=-23:TP=-3", "-ar", "16000"]
        + ["-b:a", "64k", "-f", "mp3", "-"],
        check=True,
        capture_output=True,
    ).stdout


def post(url: str, **kwargs) -> requests.Response:
    # A redirect would pass our key on to wherever it points
    return requests.post(url, allow_redirects=False, timeout=300, **kwargs)


def ask(prompt: str, answer_key: str, is_valid, *recordings: bytes):
    """The judge's answer, or an exception: a missing or odd one must never count as a vote."""
    global spent
    content: list[dict] = []
    for label, recording in zip("AB", recordings, strict=False):
        if len(recordings) > 1:
            content.append({"type": "input_text", "text": f"Recording {label}:"})
        data = base64.b64encode(recording).decode()
        content.append(
            {"type": "input_audio", "audio_url": f"data:audio/mpeg;base64,{data}"}
        )
    content.append({"type": "input_text", "text": prompt})
    error = ""
    for _ in range(3):
        response = post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {key('OPENAI_API_KEY')}"},
            json={
                "model": JUDGE,
                "store": False,
                "reasoning": {"effort": "low"},
                "input": [{"role": "user", "content": content}],
            },
        )
        if response.status_code != 200:
            # Not the message, which can quote part of the key
            error = f"HTTP {response.status_code}"
            if response.status_code != 429 and response.status_code < 500:
                break
            time.sleep(5)
            continue
        body = response.json()
        usage = body["usage"]
        spent += (
            usage["input_tokens"] * PRICE_IN + usage["output_tokens"] * PRICE_OUT
        ) / 1e6
        text = "".join(
            part.get("text", "")
            for item in body["output"]
            if item["type"] == "message"
            for part in item["content"]
        )
        try:
            answer = json.loads(re.search(r"\{.*\}", text, re.S)[0])[answer_key]
            if is_valid(answer):
                return answer
        except (KeyError, TypeError, ValueError):
            pass
        error = f"unusable answer: {text[:200]}"
    raise RuntimeError(f"No answer from the judge: {error}")


def speak(voice: str, phonemes: str, path: Path) -> Path:
    """A free local voice (Piper), told exactly which sounds to make."""
    if path.exists():
        return path
    folder = f"{voice[:2]}/{voice.split('-')[0]}/{voice.split('-')[1]}/medium"
    model = download(f"{PIPER}/{folder}/{voice}.onnx", CACHE / f"{voice}.onnx")
    config = json.loads(
        download(
            f"{PIPER}/{folder}/{voice}.onnx.json", CACHE / f"{voice}.json"
        ).read_text()
    )
    # A sound the voice doesn't know must stop us, not be skipped
    ids = [1, 0]
    for phoneme in phonemes:
        ids += config["phoneme_id_map"][phoneme] + [0]
    ids.append(2)
    audio = (
        onnxruntime.InferenceSession(str(model))
        .run(
            None,
            {
                "input": np.array([ids], np.int64),
                "input_lengths": np.array([len(ids)], np.int64),
                "scales": np.array([0.667, 1, 0.8], np.float32),
            },
        )[0]
        .squeeze()
    )
    samples = (audio / np.abs(audio).max() * 26000).astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(config["audio"]["sample_rate"])
        out.writeframes(samples.tobytes())
    return path


def known_recordings() -> dict[str, list[tuple[str, bytes]]]:
    """Kind -> [(sentence text, recording)]."""
    CACHE.mkdir(parents=True, exist_ok=True)
    known: dict[str, list[tuple[str, bytes]]] = {"native person": []}
    rows = CACHE / "fleurs.json"
    if not rows.exists():
        found = []
        # Spread out, as neighbouring rows are the same sentence
        for offset in (0, 60, 120, 180):
            response = requests.get(f"{FLEURS}&offset={offset}&length=1", timeout=120)
            response.raise_for_status()
            row = response.json()["rows"][0]["row"]
            download(row["audio"][0]["src"], CACHE / f"fleurs-{offset}.wav")
            found.append([offset, row["raw_transcription"]])
        rows.write_text(json.dumps(found, ensure_ascii=False))
    for offset, text in json.loads(rows.read_text()):
        known["native person"].append((text, level(CACHE / f"fleurs-{offset}.wav")))
    for kind in ("native", "consonant", "stress", "english"):
        voice = "en_US-ryan-medium" if kind == "english" else "el_GR-joy-medium"
        known[kind] = [
            (
                SENTENCES[sentence],
                level(speak(voice, sounds[kind], CACHE / f"{kind}-{sentence}.wav")),
            )
            for sentence, sounds in PHONEMES.items()
        ]
    return known


def load(folder: Path) -> dict[tuple[str, str], bytes]:
    recordings = {}
    for path in sorted(folder.glob("*__*.mp3")):
        label, sentence = path.stem.rsplit("__", 1)
        if sentence not in SENTENCES:
            sys.exit(f"{path.name}: the sentence must be one of {', '.join(SENTENCES)}")
        recordings[label, sentence] = level(path)
    return recordings or sys.exit(f"No <label>__<sentence>.mp3 files in {folder}")


def stop_unless(spend: bool) -> None:
    if not spend:
        print("Nothing sent. Pass --spend to do it.")
        sys.exit()


def run_blind(jobs: list, work, spend: bool) -> list:
    """Do the jobs in random order, and return the answers in the order they were given."""
    print(
        f"{len(jobs)} calls to the judge, expected cost about ${len(jobs) * 0.01:.2f}"
    )
    stop_unless(spend)
    order = random.sample(range(len(jobs)), len(jobs))
    with ThreadPoolExecutor(8) as pool:
        answers = dict(
            zip(order, pool.map(lambda i: work(jobs[i]), order), strict=True)
        )
    return [answers[i] for i in range(len(jobs))]


def report_gates(gates: list[tuple[str, float, bool]]) -> None:
    for name, value, passed in gates:
        print(f"  {'pass' if passed else 'FAIL'}  {name}: {value:.0f}")
    print(f"  cost of judging: ${spent:.2f}")
    if not all(passed for _, _, passed in gates):
        sys.exit("The judge got known recordings wrong, so there is no result.")


def judge(args: argparse.Namespace) -> None:
    known = known_recordings()
    jobs = [
        ((kind,), text, recording)
        for kind in ("native person", "native", "english")
        for text, recording in known[kind]
    ]
    jobs += [
        ((label, sentence), SENTENCES[sentence], recording)
        for (label, sentence), recording in load(args.folder).items()
    ]
    jobs *= args.repeats
    answers = run_blind(
        jobs,
        lambda job: ask(
            SCORE_PROMPT.format(text=job[1], cues=CUES),
            "nativeness",
            lambda n: type(n) in (int, float) and 0 <= n <= 100,
            job[2],
        ),
        args.spend,
    )
    scores: dict[tuple, list[float]] = {}
    for (name, _, _), answer in zip(jobs, answers, strict=True):
        scores.setdefault(name, []).append(answer)
    print("Known recordings:")
    people, computer, english = (
        mean(scores[kind,]) for kind in ("native person", "native", "english")
    )
    report_gates(
        [
            ("native people, 75 or more", people, people >= 75),
            ("a native computer voice, 75 or more", computer, computer >= 75),
            ("an English computer voice, 25 or less", english, english <= 25),
        ]
    )
    print(
        "\nNativeness, 0 to 100. Only a strong accent shows here: a third of one still scored 97 "
        "in our tests.\nUse `compare` for finer differences."
    )
    labels = {name[0] for name in scores if len(name) == 2}
    for label in sorted(labels):
        by_sentence = {
            n[1]: mean(s) for n, s in scores.items() if n[0] == label and len(n) == 2
        }
        detail = "  ".join(
            f"{s} {score:.1f}" for s, score in sorted(by_sentence.items())
        )
        print(f"  {mean(by_sentence.values()):5.1f}  {label}: {detail}")


def compare(args: argparse.Namespace) -> None:
    known = known_recordings()
    recordings = load(args.folder)
    # (what it tests, sentence, the one we expect or ask about, the other)
    pairs = [
        (kind, text, good, bad)
        for kind in ("consonant", "stress")
        for (text, good), (_, bad) in zip(known["native"], known[kind], strict=True)
    ] * 2
    first = {s for label, s in recordings if label == args.first}
    second = {s for label, s in recordings if label == args.second}
    shared = sorted(first & second) or sys.exit("They have no sentence in common")
    pairs += [
        (s, SENTENCES[s], recordings[args.first, s], recordings[args.second, s])
        for s in shared
    ] * args.repeats
    # Both orders, as a judge that is guessing tends to choose the second
    jobs = [(*pair, swap) for pair in pairs for swap in (False, True)]

    def first_wins(job) -> bool:
        _, text, one, other, swap = job
        recordings = (other, one) if swap else (one, other)
        answer = ask(
            PAIR_PROMPT.format(text=text, cues=CUES),
            "more_native",
            lambda choice: choice in ("A", "B"),
            *recordings,
        )
        return answer == ("B" if swap else "A")

    wins: dict[str, list[bool]] = {}
    for job, won in zip(jobs, run_blind(jobs, first_wins, args.spend), strict=True):
        wins.setdefault(job[0], []).append(won)
    print("Known recordings:")
    consonant, stress = sum(wins["consonant"]), sum(wins["stress"])
    report_gates(
        [
            ("heard one wrong consonant, 7 of 8 or more", consonant, consonant >= 7),
            ("heard one misplaced stress, 6 of 8 or more", stress, stress >= 6),
        ]
    )
    print(f"\nHow often {args.first} sounded more native than {args.second}:")
    for sentence in shared:
        print(f"  {sentence}  {sum(wins[sentence])} of {len(wins[sentence])}")
    clear = [
        mean(wins[s]) for s in shared if mean(wins[s]) <= 0.2 or mean(wins[s]) >= 0.8
    ]
    print(
        f"\nClear on {len(clear)} of {len(shared)} sentences. Believe a difference only if it is "
        "clear, and the same way round, on most of at least four,\nand for several voices, not one pair."
    )


def make(args: argparse.Namespace) -> None:
    voices = dict(voice.split("=", 1) for voice in args.voice)
    sentences = args.sentences.split(",")
    if len(set(sentences)) < len(sentences):
        sys.exit("--sentences has a repeat, which would be paid for twice")
    todo = [
        (args.folder / f"{name}-{args.model}__{s}.mp3", voice_id, SENTENCES[s])
        for name, voice_id in voices.items()
        for s in sentences
    ]
    # One label could otherwise end up holding two different voices
    if existing := [
        path.name
        for name in voices
        for path in args.folder.glob(glob.escape(f"{name}-{args.model}__") + "*.mp3")
    ]:
        sys.exit(f"Already there, so use another folder or name: {existing}")
    characters = sum(len(text) for _, _, text in todo)
    print(
        f"{len(todo)} recordings, {characters} characters of ElevenLabs credit, "
        f"at most about ${characters * PRICE_CHARACTER:.2f}"
    )
    if characters > args.max_characters:
        sys.exit("That is more than --max-characters")
    stop_unless(args.spend)
    args.folder.mkdir(parents=True, exist_ok=True)
    for path, voice_id, text in todo:
        response = post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
            params={"output_format": "mp3_44100_128"},
            headers={"xi-api-key": key("ELEVENLABS_API_KEY")},
            json={"text": text, "model_id": args.model}
            # The older model refuses to be told the language
            | (
                {"language_code": "el"}
                if args.model != "eleven_multilingual_v2"
                else {}
            ),
        )
        if response.status_code != 200:
            sys.exit(f"{path.name}: HTTP {response.status_code}")
        with path.open("xb") as file:  # never overwrite
            file.write(response.content)


def at_least_one(text: str) -> int:
    if (number := int(text)) < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(required=True)
    command = commands.add_parser("make", help="generate recordings with ElevenLabs")
    command.add_argument("folder", type=Path)
    command.add_argument("--voice", action="append", required=True, metavar="NAME=ID")
    command.add_argument("--model", required=True)
    command.add_argument("--sentences", default=",".join(SENTENCES))
    command.add_argument("--max-characters", type=int, default=1000)
    command.set_defaults(run=make)
    command = commands.add_parser("judge", help="score each voice on its own")
    command.add_argument("folder", type=Path)
    command.add_argument("--repeats", type=at_least_one, default=2)
    command.set_defaults(run=judge)
    command = commands.add_parser("compare", help="play two voices side by side")
    command.add_argument("folder", type=Path)
    command.add_argument("first")
    command.add_argument("second")
    command.add_argument("--repeats", type=at_least_one, default=2)
    command.set_defaults(run=compare)
    for command in commands.choices.values():
        command.allow_abbrev = False  # so that nothing shorter than --spend spends
        command.add_argument(
            "--spend", action="store_true", help="really make the paid requests"
        )
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
