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

## Visual checklist (10 questions, each tagged with its source)

Answer yes/no against the rendered image, not the source text.

1. Is the first thing the eye sees the conclusion? (N1,N3)
2. Does the first paragraph give the recommendation, conclusion or reason for
   writing, with no preamble? (N1)
3. Are supporting arguments grouped in 2-4 sections, ordered logically, each
   group summarized by the heading above it? (N2)
4. Does each heading say what the section concludes, not just its topic —
   meaningful, not clever? (N2,N3)
5. Do the first two paragraphs carry the most important information, so a
   scanner sees it in the first fixations on the left of each line? (N3)
6. Is any block of text taller than ~5 lines? (N4)
7. Do bullets start with their key word, with keywords highlighted and one
   idea per bullet or paragraph? (N3)
8. Are details, outputs and supplementary information after the main text,
   not before? (N4)
9. Are sentences short (average 15-20 words, none over 40) and lists used for
   3 or more items? (N4)
10. Is there a clear introduction → development → closing arc, with a closing
    that states the next step or what is unknown? (N5)

## The loop

1. Write the draft (scratch/answer.md for reports over ~15 lines).
2. Render: `~/local-llm-lab/manos/.venv/bin/python3 ~/local-llm-lab/tools/render_answer.py scratch/answer.md`
   (or system python3; the tool picks google-chrome headless, else wkhtmltoimage,
   else playwright).
3. Look at every PNG with read_image.
4. Answer the 10 questions yes/no with one short reason each.
5. Fix every "no" without losing facts; re-render and re-check.