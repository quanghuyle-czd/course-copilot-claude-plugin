---
name: draft-content
description: Write or revise one piece of course content that already exists as a file, such as a lesson, lecture, lab, quiz or assignment. Use when the user asks to draft, expand or rewrite a specific part of a course.
---

# Draft content

Each piece of content is one markdown file in `text/`, created by `course add` and placed in the outline. If the file does not exist yet, create it first (see the `course-outline` skill): it starts as a placeholder, its heading and metadata block.

Write in a draft, never in the course's file: `course draft start <id>` copies the file to `text/<id>.draft.md`, which nothing in the course lists or links to, so half-done work never shows. If a draft of it already exists, carry on in that one.

Needs a course repo (a folder with `course.yaml` at or above it; a session opened in one is told so). Outside one, stop and offer the `course-onboarding` skill rather than carrying on freehand, since nothing would check the result.

1. Read `context.md` for audience, how the course is taught and tone, then `style.md` for how this instructor writes. Follow the link under the exemplar for this type of file and read that file in full: write to match it, not a generic textbook voice. If the style guide is still empty (`course status` lists its empty sections), tell the user and ask whether to capture the style first (see the `course-onboarding` skill) or carry on without one. Then read the file itself: its metadata block says what it is for.
2. Give it the shape of its kind: the sections `course add` returned under `write_with`, or `course conventions --section "<Kind>"`, unless the course's `style.md` gives the kind its own under "Kinds of file", which wins. Write those sections, in that order, with what each says goes under it; do not add, drop or reorder sections unless the user asks. If neither describes this type, ask the user what shape they want, and offer to add it to `style.md`.
3. Run `course outline` and read the files just before and after this one, so it picks up where the last ended and does not repeat or pre-empt its neighbours.
4. Search the reference library for supporting material, and for figures where the file would be clearer with one (see the `find-references` skill). Put the id of every reference you used in the `references` field of the metadata block; that list is the record, whatever the type of file. If the file has a `## Sources` heading, also give each one a line there: its id, title and locator. If it has none, do not add one.
5. Write the content. Link to other parts of the course with relative markdown links where a reader would want to jump there. A video, podcast or other hosted recording stays where it is hosted: link to its URL, at the moment that matters if the library's transcript gives one. If it is not in the library yet, add it with `course refs link` (see the `find-references` skill) so its transcript and notes are searchable, and list its id in `references` like any other source.
6. Fill in every metadata field `course.yaml` marks as required for this type.
7. Run `course validate` and fix every error in the draft. Then show the user what changes, with `course draft diff <id>`, and tell them of any required field you could not fill honestly, such as one the user has not decided: never make one up.
8. Put it into the course only when the user says so: `course draft accept <id>` replaces the file's text with the draft's (a draft with errors is refused). Then run `course validate` again; every warning about the file is now the course's to fill.

If drafting shows the plan is wrong, for example the objectives do not hold or the file should be split, change the structure first and tell the user what changed and why.
