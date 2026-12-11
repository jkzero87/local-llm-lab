# Presentation norms — rules/presentation-norms.md

How a report must look and read on a screen. Sources copied exactly from the
task brief (2026-12-10); checklist derived from them. Use with
`tools/render_answer.py`: draft → render → look → fix.

## Sources

N1 BLUF, US Army AR 25-50: purpose and main point first — the recommendation,
conclusion or reason for writing in the first paragraph.

N2 Minto Pyramid Principle (McKinsey): start with the answer; group and
summarize supporting arguments (2-4 groups); order them logically; each level
summarizes the ideas grouped below it.

N3 Nielsen Norman Group eyetracking: people scan, they do not read every word;
the first words on the left of each line get the most fixations; the first two
paragraphs must state the most important information; use meaningful (not
clever) headings, bulleted lists, highlighted keywords, one idea per paragraph.

N4 Plain language (ISO 24495-1:2023; US Federal Plain Language Guidelines):
average sentence 15-20 words, none over 40; paragraphs of 5 sentences or less,
one topic; lists for 3 or more items; keep supplementary information separate,
after the main text.

N5 Juan's sheet "Estructura de un escrito" (UASLP, Humanidades II):
introduction, development, closing; clarity, concision, simplicity.

## Report template

Template:
REPORT — <what was done, ≤8 words>
Task: <task in ≤10 words> · Date: <YYYY-MM-DD> · Status: <done / partial / stopped, and what is pending>

1. OBJECTIVE
<1-2 sentences: what was asked and why.>

2. SCOPE
- Included: <what was covered>
- Not included: <what was left out>

3. RESULTS
- <finding 1: key word first, what it means, ≤20 words>
- <finding 2 ...> (3-5 findings, most important first; sub-bullets for detail)

4. CONCLUSIONS
- <2-3 bullets: what the results mean for Juan>

5. NEXT STEPS
- <what to do next, or what is unknown>
- <where the full data/outputs are: file paths>

Rules of the template: same 5 sections in the same order every time; use the language of Juan's message (in Spanish: OBJETIVO, ALCANCE, RESULTADOS, CONCLUSIONES, SIGUIENTES PASOS); no tables in sections 1-4 (a table only in 5 or as an appendix, if Juan asked for it); at most 2 numbers per bullet; outputs, diffs and step tables go after section 5 under "APPENDIX" only when the task asks to show them.

Good example (copy verbatim):
REPORT — Answer checker (answer_lint)
Task: build and validate the answer checker · Date: 2026-12-10 · Status: done, pending Juan's review

1. OBJECTIVE
Measure whether the agent's answers follow published writing standards, and check that the measure agrees with Juan's own judgment.

2. SCOPE
- Included: 15 real sessions (10 before the new rules, 5 after).
- Not included: sessions without a final answer.

3. RESULTS
- The checker agrees with Juan: it ranks the "chaotic" diagnosis below the "improved" one.
- Structure improved: every new answer has headings and keeps details at the end.
- Narration between tool calls fell by about 80%, but did not disappear.
- Sentences got longer. This is the only measure that got worse.

4. CONCLUSIONS
- The new rules work for structure.
- Sentence length still needs work.
- With only 5 new answers, the result is preliminary.

5. NEXT STEPS
- Measure again when there are at least 10 new answers.
- Full numbers: scratch/answer-lint/before.csv and after.csv.

Bad example: scratch/render/lint_report_v2.md — why it is bad: title packed with numbers; 7 numbers in the first paragraph; five tables; section names change every report; two screens long when the decision fits in one.

## Visual checklist (every question: yes = good)

Answer yes/no against the rendered image, not the source text. Every question
is phrased so that "yes" is the good answer.

1. Does it follow the Report template with its 5 sections in order? (template)
2. Does the first paragraph give the recommendation, conclusion or reason for
   writing, with no preamble? (N1)
3. Is the content grouped into clear sections, ordered logically, each group
   summarized by the heading above it? (N2)
4. Does each heading have a meaningful name that is not clever? (N2,N3)
5. Do the first two paragraphs carry the most important information, so a
   scanner sees it in the first fixations on the left of each line? (N3)
6. Can Juan decide from the first screen (~15 lines) without scrolling? (N3)
7. Are all text blocks 5 lines or shorter? (N4)
8. Do bullets start with their key word, with keywords highlighted and one
   idea per bullet or paragraph? (N3)
9. Are details, outputs and supplementary information after the main text,
   not before? (N4)
10. Are sentences short (average 15-20 words, none over 40) and lists used for
    3 or more items? (N4)
11. Is there a clear introduction → development → closing arc, with a closing
    that states the next step or what is unknown? (N5)
12. Does every bullet have at most 2 numbers, counted with a script, not by
    eye? (template)
13. Does it look like the Good example? Compare the two images side by side.
    (template)

## The loop

1. Write the draft (scratch/answer.md for reports over ~15 lines).
2. Render: `~/local-llm-lab/manos/.venv/bin/python3 ~/local-llm-lab/tools/render_answer.py scratch/answer.md`
   (or system python3; the tool picks google-chrome headless, else wkhtmltoimage,
   else playwright).
3. Look at every PNG with read_image.
4. Answer every checklist question yes/no with one short reason each.
5. Fix every "no" without losing facts; re-render and re-check.