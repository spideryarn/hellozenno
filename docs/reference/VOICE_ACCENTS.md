# Do our voices speak Greek with a foreign accent?

Checked in December 2026, because nearly all the voices in `ELEVENLABS_VOICE_POOL` belong to English speakers. **We detected no strong foreign accent in the 12 voices tested (of 18), and no consistent gain from changing voice or model**, though Greek speakers' voices did better on one longer sentence. So nothing was changed. A mild accent could have been missed, and no Greek person has listened yet.

See also: `AUDIO.md` (how audio is made and stored), `scripts/voice_accent_eval.py` (the check, to run again).

## Checking a new voice or model

```bash
export OPENAI_API_KEY=... ELEVENLABS_API_KEY=...
uv run scripts/voice_accent_eval.py make /tmp/accents --model eleven_v4 --voice Katerina=t7C9cEkpMwHG1IMZlJJ5 --voice Alicia=BFd5oBc2DDna33pSi4Gf
uv run scripts/voice_accent_eval.py judge /tmp/accents
uv run scripts/voice_accent_eval.py compare /tmp/accents Katerina-eleven_v4 Alicia-eleven_v4
```

- `make` costs 265 characters of ElevenLabs credit per voice for all five sentences, and refuses to start a run above `--max-characters`.
- `judge` scores each recording on its own. It catches a strong accent and misses a mild one.
- `compare` plays two voices side by side, and hears much smaller differences.
- Both say how many calls they will make first. Each costs OpenAI credit, about one cent, and nothing limits the total.
- Both also play the judge recordings with a known answer, and give no result if it gets those wrong. This is a short version of the checks below. They download those: a few from FLEURS (native speakers, CC BY 4.0), the rest made with free Piper voices.
- One pair of voices can look clear by luck. Compare several before believing it.
- It only knows Greek. Another language needs its own sentences and known recordings, checked the same way first.

## What we found

Each recording on its own, 0 to 100:

| Voices | Model | Score |
| --- | --- | --- |
| 12 of our 18 | `eleven_multilingual_v2` (in use) | 96 to 98 |
| the same 12 | `eleven_v4` | 97 to 99 |
| 8 library voices of Greek speakers | both | 97 to 99 |
| *For scale: 17 native Greek people* | | *71 to 98, mostly 97* |
| *One of our voices made to read with an English accent* | `eleven_flash_v2` | *2 to 3* |

Single words ("ευχαριστώ") from the same 12 voices scored 96 to 98.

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
- A phoneme recogniser (`facebook/wav2vec2-lv-60-espeak-cv-ft`) also found nothing English in any of the voices. It only detects strong English accents.

Two traps, if you repeat this:

- The prompt has to make the judge write down the sounds it hears before scoring. Without that, it describes the sentence it was shown, and Gemini called a strong American accent perfect Greek.
- The app adds pauses to sentences on `eleven_multilingual_v2`. Compare recordings made the same way, or the judge hears the pauses too.

## If we want Greek speakers' voices anyway

The evidence for them is one sentence out of five, but nothing counts against them. Four are "Infinity" voices like ours, which ElevenLabs says have no end date: Katerina `t7C9cEkpMwHG1IMZlJJ5`, Yiannis `2KCRgZhHPaecTJfl6gAl`, Nikos `QnPbsq4pmOZkrE4RQQCA` and Dimitris `oM0rTT4KZZcrSuEN0UnQ`. They cost the normal rate and work by ID on our plan, without adding them to the account. Other library voices belong to people who can withdraw them, with up to two years' notice. Only then would it be worth choosing voices per language.

ElevenLabs [says](https://elevenlabs.io/docs/overview/capabilities/text-to-speech/eleven-v4) that `eleven_v4` gives "fluent, natural-sounding speech in the target language — rather than carrying over the reference voice's accent". Our results fit that, but `eleven_multilingual_v2` did just as well in Greek. We haven't tested any other language.
