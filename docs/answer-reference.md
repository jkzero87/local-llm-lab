# Answer reference — where every answer_lint check comes from

Every metric in `tools/answer_lint.py` is labeled with its source (R1–R5) below.
Sources R1–R4 are published writing standards; R5 is our own convention, not a
published standard.

## R1 — Juan's sheet "Estructura de un escrito" (UASLP, Humanidades II)

- Order of a written piece: **introduction, development, closing**.
- Qualities of good writing: **clarity, concision, simplicity**.

Used for: `main_first` (the first prose block states the result — the
introduction's job) and `has_closing` (the last block closes: next step, open
question, or an explicit "Closing"/"Siguiente"/"Next").

## R2 — ISO 24495-1:2023, Plain language

- 4 principles: **relevant, findable, understandable, usable**.
- **Structure the document for readers.**
- **Headings that predict what comes next.**
- **Keep supplementary information separate** (from the main text).

Used for: `headings_count` (R2 wants structure; a long answer with zero
headings hides its structure) and `details_separated` (code blocks and long
outputs belong after the main text, not before it).

## R3 — US Federal Plain Language Guidelines (plainlanguage.gov)

- **Main message first.**
- Average sentence length **15–20 words**; **no sentence over 40 words**.
- Paragraphs of **5 sentences or less**, **one topic** per paragraph.
- **Lists in bullets when 3 or more items.**

Used for: `avg_sentence_words`, `max_sentence_words`, `sentences_over_40`,
`paragraphs_over_5_sentences`.

## R4 — INFLESZ scale (Barrio-Cantalejo et al., An. Sist. Sanit. Navar. 2008)

- Flesch-Szigriszt index:

      206.835 - 62.3 * (syllables / words) - (words / sentences)

- Bands:

      < 40   very difficult
      40-55  somewhat difficult
      55-65  normal
      65-80  fairly easy
      > 80   very easy

- Target for Spanish answers: **>= 55** (normal or better).
- For English answers use Flesch Reading Ease, with the same bands as reference
  only (the INFLESZ formula does not apply to English).

Used for: `szigriszt` score and its INFLESZ band (Spanish answers); Flesch
Reading Ease for English answers.

## R5 — Our own rules (~/.dsh/AGENTS.md; not a published standard)

- **No text between tool calls except the bare line `STEP k/N`.**
- **One language** (the language of the user's message) from start to end.
- **Never claim output was "shown above"** if it is not in the reply.

Used for: `between_text` (assistant text between tool calls that is not a bare
`STEP k/N` line), `lang_mix` (words from the other language outside code),
`shown_claims` ("shown above", "see above", "se mostró arriba", "ver arriba").

## Thresholds summary (used by the PASS/FAIL per source)

| Source | Metric | Threshold |
|--------|--------|-----------|
| R1/R3 | main_first | first non-empty prose line states a result (not heading/list/table/"STEP") |
| R1 | has_closing | last block is next step / open question / "Closing"/"Siguiente"/"Next" |
| R3 | avg_sentence_words | 15–20 words (soft reference band) |
| R3 | max_sentence_words / sentences_over_40 | 0 sentences over 40 words |
| R3 | paragraphs_over_5_sentences | 0 paragraphs over 5 sentences |
| R2 | headings_count | >= 1 heading for long answers |
| R2 | details_separated | long outputs/code after the main text, not before it |
| R4 | szigriszt (Spanish) | score >= 55 (INFLESZ band "normal" or better) |
| R4 | flesch (English) | reference bands only, same as INFLESZ bands |
| R5 | between_text | 0 non-bare-STEP texts between tool calls |
| R5 | lang_mix | 0 words from the other language outside code |
| R5 | shown_claims | 0 "shown above"-style claims |