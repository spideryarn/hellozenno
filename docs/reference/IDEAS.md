# Ideas for the future

Where Hello Zenno might go. Nothing here is planned or scheduled: an idea leaves this file when it becomes a plan
in `docs/planning/` or is dropped.

For now (Greg, 2026-12-24): *"let's just get the current version of the site working well, and we'll come back to
all of that stuff in the, in the future."*

See also:
- `docs/reference/LEARN_FROM_SOURCEFILE_MVP.md` - the flashcards the coaching idea builds on
- `docs/reference/AUDIO.md` - how audio works today

## 1. Rewrite the Python backend in TypeScript

> I want to rewrite the Python backend in TypeScript, so it's just one unified code base rather than having front
> end and back end separated. And that's going to have a whole bunch of implications.

Suggestion from Claude: until then, prefer not to add large new pieces to the Python backend that would have to be rewritten.

## 2. Live audio coaching

> I want to emphasize live audio, so I can just have a conversation as I'm walking down the street, and it would
> use something like GPT Real Time or GPT Live to coach me.

How a session might work:

1. **Before:** prompts suggest vocabulary, phrases, syntax or topics to cover, using the spacing effect and ideas
   from the dynamic flashcards, with some examples generated in advance.
2. **During:** the live coach gets that material, with guidance on how to coach and "a bit of flexibility".
3. **After:** the conversation updates "some kind of log of what I've learned and what went well and what I was
   struggling with".
4. **Next time:** the log shapes the next session:

> [it] would remind me of stuff I learned last time, or that I might be about to forget, or that I was struggling
> with, help me practice and get gradually adaptively more difficult.

## 3. Perhaps a native app

> This is actually a big whole other app of its own. And it may be that we end up rebuilding everything as a native
> app, because really I think for the most part I'm going to use this on a phone or iPad.

Suggestion from Claude: settle this before starting on 1 or 2, because it could change how both are built.

All quotes are Greg's, 2026-12-24; the steps in 2 summarise the same message.
