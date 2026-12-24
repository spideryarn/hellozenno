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

## 4. Fewer, harder tests

> Maybe we can add a note to the todo or future ideas to rewrite a lot of the tests to be better. I don't know if that
> means fewer mocks, more real world stuff. (In general, I'd rather have fewer, harder tests)

Suggestion from Claude, after a quick look at both suites:

- **Why:** word audio failed on every new recording for over a year while the tests passed. They built the tables from the models, not the migrations, and faked ElevenLabs completely.
- **Pattern to copy:** real migrations and the real client library, with only the outside server faked. PR #14 does this for audio, and `frontend/src/ssr.integration.test.ts` does it for the SvelteKit server. Real paid calls go in a separate check, run on purpose.
- **Mostly mocks:** `test_vocab_llm_utils.py` replaces our own LLM function, then mostly checks that the canned answer comes back. Harder: process one source from upload to saved words and phrases, faking only the LLM's server.
- **Merge or delete:** `test_views_smoke.py` mostly checks that some HTML came back; `frontend/src/demo.spec.ts` checks that 1 + 2 is 3.
- **Not run by CI:** the Playwright tests in `frontend/e2e/`.

The preference itself is in [TESTING.md](TESTING.md), where someone writing a test will see it.

## 5. Pay the AI only when somebody needs the answer

From reading the code (2026-12-24). No amounts of money worked out. The AI never writes text for signed-out readers.

**When Learn starts work.** Opening a text's Learn page, before pressing "Start practice", already:

- asks the AI to fill in the details of words that lack them
- if any of the 10 practice cards has no saved sentence, has it write a whole batch, and keeps only as many as are missing
- fetches the audio for the first 3 cards.

This makes practice start quickly. Waiting for the button would save paying for people who only look, but
everybody else would wait after pressing it. Left as it is for now: few people use the site, and the choice is Greg's.

**Searches that pay again.** When the AI finds one match for a word we don't have, we save it. When it finds several,
or suggests other spellings, we save nothing. So the same search, a reload, or the Back button asks the AI again. Opening
such a word's page asks twice: once there, and once on the search page it leads to. Saving the AI's answer for each
language and search would fix all of these. It needs a new table, and a rule for when an answer is too old.

## 6. Read fewer columns straight from the database

Suggestion from Claude. The list pages read five tables themselves, through Supabase, and can read every column of
them: see "New Tables" in `backend/docs/MIGRATIONS.md`. They don't need all of these:

- **`created_by_id`**, who added an item, as an ID. The lists use it for "Created By" and to decide who sees a delete
  button. Closing it breaks both, and the queries that ask for it, until the lists come from our API instead.
- **`sentence.generation_metadata`**, how a sentence was generated. No page reads it from the database, so closing it
  should break nothing.
- **`sentence.audio_data`**, old recordings that the app no longer plays. No page reads it. Deleting the column would
  do instead, once the recordings are copied or no longer wanted.

Postgres can grant some columns of a table. But then a query for `*` fails, and so does one for any column that was
left out, so check every query first. New columns would also need their own grant.

## 7. A "Write this entry again" button

Suggestion from Claude. When a word's translation or details are poor, the only way to correct them is to delete the
word and open it again. That also deletes its word forms, so they disappear from texts until those are processed
again. And if other people added some of the word forms, only an admin can do it.

A button on the lemma page, for the person who added it or an admin, would have the AI write the entry again. It would
replace only what the AI wrote, and keep the word forms, their links to texts, and the recordings.

## 8. Translate a whole text again

Suggestion from Claude. A text is translated once, and processing it again keeps that translation. If it's poor, the
only way to get another is to upload the text again. A button like the one in 7 could replace just the translation,
for the person who added the text or an admin.

## 9. Small fixes for the next batch

From Claude, 2026-12-24. All but the rough translations (#52) are older faults.

- **Do this one first: deleting a text doesn't stop its processing.** The queue in `SourcefileHeader.svelte` goes on,
  so it can start more paid requests until the page closes. Stop it when the delete succeeds.
- **Say when a text wasn't made, even after the reader has left the page.** Refused uploads and typed texts
  already do. Generating a text with AI (on a source's page and on the Generate page) and adding a web link
  show the error only in their form, so a reader who has left may believe that it worked. The message should name the
  text or link, and not reload or redirect the page the reader is on.
- **The admin's list of users.** If the database query fails, `backend/views/admin_api.py` answers with an empty list
  or a total of 0, so the page says "No data". It should answer with an error, which the page already shows. The order
  also needs the user's id as a second key, or users with equal values can repeat or go missing between pages. And the
  "Target Lang" heading can be clicked, but sorts by when users joined.
- **Saving a description.** When it fails, the reader sees two alerts, from the page's header and from the editor.
  One is enough.
- **Starting a second text while the first is being sent.** The reader can close the box, open it again and begin
  another. When the first is created, its page opens and the second draft is lost. The box shouldn't open again until
  the first is done.
- **A text that is too large.** Vercel refuses it with a 413 that isn't JSON, so the reader is told that we couldn't
  confirm whether it was created. Check for 413 before reading the answer, and say that the text is too large.
- **The link to a new AI text, if its folder is renamed meanwhile.** The text is saved, but the link that
  `generate_sourcefile_api` returns has the folder's old address, so it opens a 404. Use the locked folder's slug.
- **Example sentences with no page.** Some in `LemmaContent.svelte` have no slug, so `SentenceCard.svelte` links to
  `/sentence/` with nothing after it. Show them without a link.
- **Two tests that check less than they say.** The test of the generated routes compares `ROUTES` only, not the enum or
  `RouteParams`. The test of folder sorting doesn't ask for the default order, newest first.
- **A move that is refused says nothing.** `SourcefileHeader.svelte` sets the error, but `FileOperationsSection.svelte`
  shows a different variable of its own.
- **Logging in through another tab.** On the lists of lemmas, wordforms, sentences and phrases, the delete button then
  appears, but says that a login is needed. Read `data.session` when the button is pressed, not when the page opens.
- **A false "CRITICAL" in the server's log.** The lists of lemmas, sentences and phrases write it for every good page,
  as the server never has a Supabase client there. They need the `browser &&` check that wordforms has.
- **The test of the five lists on the server** (`ssr.integration.test.ts`) gives every table the same rows, so a list
  that reads the wrong table, or leaves out `created_by_id`, would pass. Answer only for the right table, and check
  the `select`.
- **A finished entry can keep rough translations.** If the AI's full answer for a word has no translations, the ones
  that came with a word form stay (such as "they landed"), and the entry is marked finished. Before #52 an empty
  translation was saved instead. Accepted for the December release. Leaving the entry unfinished could mean paying the
  AI each time somebody opens the word, so a fix needs a limit on how often it tries again.
  A check of production in December 2026 found that finished entries without a translation are rare, and none is recent.
- **Paying twice for one word.** Two requests at the same moment can both ask the AI, as the lock only covers saving
  the answer. See `complete_lemma_metadata` in `sourcefile_utils.py`, and `store_utils.py`.
- **Learn can show an empty translation** when its summary runs out of time. The details that arrive afterwards are
  saved, but the open page doesn't use them (`learn_api.py`, and `ensureWarmingQueue` in Learn's `+page.svelte`). Not
  reproduced yet.

## 10. A way back in for someone who forgets their password

From Claude, 2026-12-24, from reading the code. There is none today:

- An email address and a password are the only way to log in: no Google or similar, and no login link or code by email.
- The login page has no "Forgot password?", and nothing in the code asks Supabase for a reset email.
- Nobody can change their password on the site either, even while logged in. The profile page only sets the language.
- Signing up again with the same address doesn't reset the password. At best the reader sees "User already exists or
  another issue occurred".

Someone still logged in on another device stays logged in there. Anyone else can only write to the contact address, or
start again with another email address and lose what they added.

**Helping one person by hand** may not work the obvious way. The site's login library is set to refuse the kind of link
that Supabase's dashboard should send for a password recovery, and there is no page to type a new password on. Not tried.

**Emails probably don't reach readers today.** Sign-ups confirm themselves without one, and Supabase last sent a
confirmation email in April 2025. Its built-in sender only writes to members of the project's own team, two messages an
hour ([its docs](https://supabase.com/docs/guides/auth/auth-smtp)).

**Two ways to fix it.** The choice is Greg's, and we could do both.

*Reset by email* works for everybody whose address is real. It takes:

- First, our own email service set up in Supabase, with an address on our domain to send from.
- "Forgot password?" on the login page. It should say the same thing whether or not the address has an account.
- A page to choose a new password, which logged-in readers could use too. The link in the email should also work in a
  different browser or on another device, which needs a small server route that checks the link's token.

*A Google button* needs no emails. Google login is already switched on in Supabase, but the site has no button for it.
It takes:

- The button on the login page, and bringing the reader back to the page they were on.
- A check that the Google settings in Supabase still work, and that it sends people back to the www site.
- A test that it opens the reader's existing account. Supabase
  [joins the two](https://supabase.com/docs/guides/auth/auth-identity-linking) if the email address is the same.

It only helps people whose Google account has the address they signed up with. Anyone else would get a new, empty account.

All quotes are Greg's, 2026-12-24; the steps in 2 summarise the same message.
