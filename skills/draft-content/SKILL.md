---
name: draft-content
description: Write or revise one piece of course content, such as a lesson, lecture, lab, quiz, assignment or syllabus. Use when the user asks to draft, expand, rewrite or change a specific part of a course, or a slide deck or handout that belongs to it.
---

# Write content

The course is the user's own files, in their folders. New content is a file there, and a revision is a change to the file they have. `course-copilot/` only indexes those files: `text/<id>.md` holds a file's text, for finding and reading, and its metadata block holds what the course notes about it (objectives, references, assessment). Never write content in `text/`.

It needs a course; where there is none, offer `start-course` instead.

## Before writing

1. Read `context.md` for audience, how the course is taught and tone, then `style.md` for how this instructor writes. Follow the link under the exemplar for this kind of file, read it in full, and look at the user's file it was made from (its `original`): write to match it, not a generic textbook voice. If the style guide is still empty (`course status` lists its empty sections), tell the user and ask whether to capture the style first (see the `start-course` skill) or carry on without one.
2. Find its entry in `course outline --meta`. Something new needs one first: `course add <type> "<title>"` with its place (see the `plan-outline` skill). Read the entry's metadata, which says what the piece is for, and the text of the files just before and after it, so it picks up where the last ended and does not repeat or pre-empt its neighbours.
3. Give it the shape of its kind: the sections `course add` returned under `write_with`, or `course conventions --section "<Kind>"`, unless `style.md` gives the kind its own under "Kinds of file", which wins. Write those sections in that order; do not add, drop or reorder them unless the user asks. If neither describes this kind, ask what shape they want, and offer to add it to `style.md`.
4. Search the reference library for supporting material, and for figures where one would make it clearer (see the `find-references` skill).

## Something new

1. **Where and in what format.** Put it where the user keeps files like it, named the way theirs are, in the format those are in: if labs are Word files in `Week N` folders, it is a Word file in this week's folder. If there is nothing to follow, propose a place and a format and ask.
2. **Write it** with whatever this session has for that format, such as its Word or PowerPoint skill. If nothing here can write the format well, say so and offer one that can be written. Where they have a file of the same kind, start from a copy of it so that it looks like theirs. Never write over an existing file.
3. **Look at it** if you can: `course convert <file> --pdf <scratch path>` renders a deck or Word file where LibreOffice is installed. Fix text that overflows and layouts that broke.
4. **Index it:** `course adopt <file> --for <id>`. The entry keeps its place, title and metadata and gains the file's text. If its neighbours in the outline say when they happen, give it a `when` too, with `course outline` and `course organize`.

## A change to a file they have

1. Work on the file itself, found through `original` in its entry's metadata. Read the file, not only its text in the index.
2. It is their only copy. Say what you will change and ask, unless they have just asked for exactly that change. If it is a large rewrite, offer to write a new file beside it instead.
3. Change only what was agreed, and keep the file's layout, styles, notes and pictures. Then look at it, as above.
4. The index follows by itself when your turn ends. `course materials refresh <file>` does it at once.

If the only version is online, or in a format nothing here can write, give the user the new wording to put in themselves.

## Then

- Put the id of every reference used in `references` in the entry's metadata, whatever the kind; that is the record. If the file has a Sources section, give each one a line there too: its title and its `source` link. If it has none, do not add one.
- Fill in the metadata fields `course.yaml` marks as required for this type. Tell the user of any you could not fill honestly, such as one they have not decided: never make one up.
- For work that checks students, such as a quiz or an exam, write `covers`: which questions check which files (`course conventions --section "The outline"`). `course coverage` shows what nothing checks yet.
- A video, podcast or other recording stays where it is hosted: link to its URL, at the moment that matters if the library's transcript gives one.
- Run `course validate`, fix any error, and tell the user which file you wrote or changed and what is in it.

If writing shows the plan is wrong, for example the objectives do not hold or the piece should be split, change the outline first and tell the user what changed and why.
