# Do our voices sound native?

Learners copy what they hear, and most can't tell when a voice has a foreign accent. So we check, with an AI judge. We keep **every** voice that passes, whether or not we like it, because hearing many voices stops a learner getting used to just a few.

**Greek, December 2026: 23 voices passed**, 11 of them Greek speakers' and 12 of our usual ones; 10 women and 13 men. They use the `eleven_v4` model. The other six usual ones aren't tested yet. The check can miss a slight accent, and no Greek person has listened yet. **No other language has been checked.**

See also: `AUDIO.md` (how audio is made and stored), `scripts/voice_accent_eval.py` (the check, to run again).

## Checking a new voice or model

```bash
export OPENAI_API_KEY=... ELEVENLABS_API_KEY=...
uv run scripts/voice_accent_eval.py make /tmp/accents --model eleven_v4 --voice Katerina=t7C9cEkpMwHG1IMZlJJ5 --voice Alicia=BFd5oBc2DDna33pSi4Gf --spend
uv run scripts/voice_accent_eval.py judge /tmp/accents --spend
uv run scripts/voice_accent_eval.py compare /tmp/accents Katerina-eleven_v4 Alicia-eleven_v4 --spend
```

- `make` costs 265 characters of ElevenLabs credit per voice for all five sentences, and refuses to start a run above `--max-characters`.
- `judge` scores each recording on its own. It catches a strong accent and misses a mild one.
- `compare` plays two voices side by side, and hears much smaller differences.
- Without `--spend`, each command only prints what it would cost, and may download the free recordings below. A call to the judge costs about one cent of OpenAI credit.
- Both also play the judge recordings with a known answer, and give no result if it gets those wrong. This is a short version of the checks below. They download those: a few from FLEURS (native speakers, CC BY 4.0), the rest made with free Piper voices.
- One pair of voices can look clear by luck. Compare several before believing it.
- It only knows Greek. For another language, see "Other languages".
- It doesn't run the phoneme check, or apply the pass mark for you.

## The pass mark

We set this before scoring the recordings that decided 13 of the 23 voices. We had already seen the other 10 voices' scores, all 96 or more. A voice passes with all of these:

- at least three different recordings, one or more on `eleven_v4`, the model Greek now uses. The rest could be on `eleven_multilingual_v2`
- an average of 90 or more out of 100 for every recording. A voice made to sound 45% English scored about 85
- closer to Greek sounds than English ones, on that model, according to the phoneme recogniser described below

A voice with any recording below 75 fails. None did. Baxter, Caleb, Darian, Elara, Elowen and Jade have only one scored recording on `eleven_v4`, so theirs is the thinnest evidence. Don't rank the voices that pass: the judge can't.

## The Greek voices

| Voice | | Notice | Recordings (on `eleven_v4`) | Lowest score | Lowest phoneme check |
| --- | --- | --- | --- | --- | --- |
| Anna | Greek speaker, woman | two years | 3 (2) | 96.5 | 0.9 |
| Chrysa | Greek speaker, woman | two years | 5 (4) | 98.0 | 1.9 |
| Dimitris | Greek speaker, man | no end date | 3 (3) | 98.0 | 1.9 |
| Elias | Greek speaker, man | two years | 3 (2) | 96.5 | 1.0 |
| Katerina | Greek speaker, woman | no end date | 7 (6) | 98.0 | 2.2 |
| Nikos | Greek speaker, man | no end date | 3 (3) | 97.0 | 2.5 |
| Panos | Greek speaker, man | two years | 3 (2) | 96.5 | 1.4 |
| Sophia | Greek speaker, woman | two years | 3 (2) | 98.0 | 1.9 |
| Stavros | Greek speaker, man | two years | 3 (2) | 96.0 | 0.8 |
| Theos | Greek speaker, man | two years | 3 (2) | 98.3 | 2.5 |
| Yiannis | Greek speaker, man | no end date | 3 (3) | 97.5 | 2.1 |
| Alicia | woman | no end date | 11 (8) | 96.5 | 2.2 |
| Baxter | man | no end date | 4 (1) | 96.5 | 3.3 |
| Caleb | man | no end date | 4 (1) | 96.0 | 3.1 |
| Darian | man | no end date | 4 (1) | 98.0 | 3.2 |
| Eddie | man | no end date | 9 (6) | 96.5 | 1.9 |
| Elara | woman | no end date | 4 (1) | 96.0 | 3.1 |
| Elowen | woman | no end date | 4 (1) | 97.0 | 3.2 |
| Jade | woman | no end date | 4 (1) | 97.0 | 2.2 |
| Lawrence | man | no end date | 6 (3) | 96.5 | 1.8 |
| Maisie | woman | no end date | 7 (4) | 96.5 | 2.1 |
| Sawyer | man | no end date | 7 (4) | 97.3 | 2.5 |
| Talia | woman | no end date | 6 (3) | 96.0 | 1.3 |

"Notice" is how long ElevenLabs promises before a voice goes, as of 24 December 2026. "No end date" is what they call "Infinity". The phoneme check was run on 1 to 6 of the `eleven_v4` recordings. Above 0 means closer to Greek sounds than English ones.

- They range from young to old, though most are middle-aged, and from about 105 to 240 Hz in pitch. All cost the normal rate, and work by ID without being added to our account.
- If one disappears, words and sentences use another, trying up to two more. A recording of a whole text always uses the first in the list, so replace that one if it goes. The check before each deploy (`check_paid_services.py`) names any that has gone. Losing even a few wouldn't matter.
- Not tested in Greek: Eldrin, Finley, Florence, Kaelen, Warren and Wyatt, from our usual ones, and more Greek speakers in ElevenLabs' library with a year or two's notice: Aria, Atlas, Eugene, Georgios, Menelaos, Theon and Zenia. Martha has a Cypriot accent. Kyriakos and Maria have "live moderation", so avoid them.

## What we found in Greek

Each recording on its own, 0 to 100:

| Voices | Model | Score |
| --- | --- | --- |
| 12 of our 18 | `eleven_multilingual_v2` (in use then) | 96 to 98 |
| the same 12 | `eleven_v4` | 97 to 99 |
| 8 Greek speakers | both | 97 to 99 |
| 11 Greek speakers | `eleven_v4`, other sentences | 96 to 99 |
| *For scale: 17 native Greek people* | | *71 to 98, mostly 97* |
| *One of our voices made to read with an English accent* | `eleven_flash_v2` | *2 to 3* |

Single words ("ευχαριστώ") from the same 12 voices scored 96 to 98. Trust that less: on the same word, the judge gave a native Greek computer voice 10, and a Spanish one 88.

Side by side, asking which sounds more native. 50% means no overall preference:

| Comparison | Sentences | Won by the first |
| --- | --- | --- |
| Greek speakers on v4, against ours on v2 | 4 short ones | 28 of 48, 20 of 48, and 43 of 80 in a final run, mostly on the same recordings |
| | 1 longer one | 47 of 48, or 46 of 48 with our added pauses shortened |
| Greek speakers on v4, against ours on v4 | 4 short ones | 49 of 96 |
| | 1 longer one | 44 of 48 |
| Ours on v4, against ours on v2 | 4 short ones | 17 of 44 |

On the short sentences the judge was mostly guessing. In the final run it chose whichever came second 63 times out of 80, and 23 of the 40 pairs swapped winner when the order was swapped. The uncertainty on that 43 of 80 (54%) is roughly 36% to 72%.

The longer sentence is a real preference that we can't explain: "Χθες το βράδυ γύρισα αργά στο σπίτι. Εσύ, τι ώρα έφτασες στη Θεσσαλονίκη;" The judge preferred the rhythm and question melody of the Greek speakers' voices. It didn't carry over to the other two-part sentence we tried, so it may be this sentence, or longer ones in general.

The pauses that `add_delays` puts in may sound slightly unnatural: on that one sentence, versions with shorter gaps won 23 of 24, though the judge was barely surer than a guess each time.

## How far to trust it

The judge is OpenAI's `gpt-6.3-astra`, which hears one or two recordings at a time and is told nothing about them. We set the pass marks before testing it on 106 recordings.

- It put a native recording above a foreign one 95% of the time (88% to 100% allowing for the few speakers), and 99% of the time among computer voices only.
- We had two real people with a foreign accent. It scored the one with a slight American accent 24 to 35, but the one who speaks Greek at the highest level (C2) 85 to 97, like a native.
- Alone, it missed an English accent blended down to 30% of full strength, wavered at 45%, and called 60% plainly English.
- Side by side, it heard the 30% accent 8 times out of 8 (only two voices), planted consonant mistakes 31 of 32 (eight recordings), and misplaced stress 25 of 32 (eight recordings). It didn't hear 15%.
- Only one judge passed, so nothing independent confirms it. `gpt-audio-1.5` gave an American computer voice 95 out of 100. Older Gemini models missed clear accents. `gemini-4-hydrogen` got its few test recordings right, but the free plan allows only 20 calls a day. Azure's pronunciation scoring [doesn't support Greek](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support?tabs=pronunciation-assessment).
- A phoneme recogniser (`facebook/wav2vec2-lv-60-espeak-cv-ft`) also put every voice closer to Greek sounds than English ones. It only detects strong English accents.

Two traps, if you repeat this:

- The prompt has to make the judge write down the sounds it hears before scoring. Without that, it describes the sentence it was shown, and Gemini called a strong American accent perfect Greek.
- The app adds pauses to sentences on `eleven_multilingual_v2`. Compare recordings made the same way, or the judge hears the pauses too.

## Why eleven_v4 for Greek

ElevenLabs [says](https://elevenlabs.io/docs/overview/capabilities/text-to-speech/eleven-v4) it gives "fluent, natural-sounding speech in the target language — rather than carrying over the reference voice's accent". It is also told which language to speak, and doesn't need the pauses that `add_delays` puts in. Our tests don't show that it is better in general: single recordings scored about the same on both models, and our own voices on it won only 17 of 44 comparisons on short sentences. But Greek speakers' voices on it did much better on the longer sentence. A short sentence takes about a second to make on it, against 0.3 seconds on the other.

## Other languages

They still use our 18 usual voices on `eleven_multilingual_v2`, or on `eleven_v4` where that doesn't support them. Nobody has checked their accents. To check one:

1. Test the judge first, with real native speakers and foreign ones, and computer voices given English sounds. It must separate them with room to spare.
2. Score three or more recordings per voice on `eleven_v4`, including native speakers' voices from ElevenLabs' library with long notice periods.
3. Give the language those that pass in `SPEECH_BY_LANGUAGE` in `backend/config.py`.

## If a native speaker can help

It takes under 10 minutes. Give them one recording of each voice, about four seconds long, in random order, with a few made to sound foreign mixed in. For each one, ask only: "native", "slightly foreign" or "clearly foreign", and which word gave it away. Take out any voice they call foreign, once they have caught the deliberate ones.
