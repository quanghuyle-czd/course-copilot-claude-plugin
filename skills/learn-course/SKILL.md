---
name: learn-course
description: Learn an existing course from the folder that holds its files, in one go. Use when the user asks to learn, import, read, bring in, migrate or convert a course they already have ("learn my course from this folder"), asks to set up a course in a folder that already holds course files, or runs this as a command. To make a course from nothing, use the start-course skill.
---

# Learn a course

The user has a folder of course files. Sort it yourself, show them the result once, and set it up when they agree. Ask nothing before that: a proposal they can correct is quicker than questions, and most answers are in the files.

Their files are the course. This adds one folder beside them, `course-copilot/`, with an index of the files and what to know to work on them. It moves, renames and changes nothing of theirs. So speak of learning the course, not of importing it, which sounds as if it goes somewhere else; a user who says "import" means this.

## 1. Is this the folder?

Look at the names in the folder, at every level.

- **It holds one course's files**: go on, however untidy it is.
- **`course-copilot/` is already there**: the course was learned before. Run `course status` and `course materials list`, and do only what is missing: take the files listed as new through steps 2 to 4, and do the parts of step 5 it lacks, such as graded work listed under `without_covers` by `course coverage`.
- **Nothing is there**: say so, and offer to make a new course (the `start-course` skill).
- **It is wider than one course**, such as a home, documents or downloads folder, or one with several courses side by side: stop there and add nothing. Name the folder that looks right, if there is one, and ask the user to open a new session in it. Several terms of the same course are one course; see step 2.

If the user named files, links or a connected service instead of a folder, use those, by the rules under "Read the material, whatever form it is in" in the `start-course` skill.

## 2. Sort the files

Take everything in the folder to be the course itself, and decide what each file is from its name, its place, and its content where those two do not settle it. Open files with `course convert <file>` where you cannot read them directly. Always open the syllabus and the schedule: they say how the term is divided and what goes where.

- **Kind.** Name it after the kinds in `course conventions --section "Kinds of file"` where one fits: a slide deck is `slides`, notes for a class are `lecture`.
- **Place.** Week, unit or module, as the course itself divides the term. The schedule outranks folder names, and folder names outrank file names. A solution goes under what it solves. The syllabus, schedule, policies and guides go in a unit "Course-wide", first. A file you cannot place goes under "Not placed"; do not guess a week.
- **Versions.** Of several versions of one file (`final_v2`, `copy`, a PDF of the same deck), take the one in use: the latest by content and date, and the editable one over its export. List the others as set aside. If two differ in a way that matters and neither is plainly later, say so in the proposal.
- **Terms.** With more than one term of the course, take the latest complete one. The others stay where they are, set aside.
- **Grades and student work** are part of the course's context, not pieces of it. They get no entries of their own; step 5 says what is noted from them.
- **Reading by others**, such as a textbook or papers, is set aside, and listed under "Works used" in `context.md`.
- **Files nobody can read yet**, such as a recording without captions or a Keynote deck, become placeholders with `pending` saying what is needed. Nothing is dropped silently.

## 3. Show it once

Before creating anything, show the whole of it in one message, short enough to check at a glance:

1. The course: title, code and term, as the files state them, and how many of the files are in it.
2. The outline: a table with one row per unit, in order, naming what goes in it.
3. What is not in the outline, each group with its reason: older versions, other terms, reading, grades and student work, files that cannot be read.
4. Only the guesses that would change the outline if they are wrong, as "I took X to be Y".
5. What will be added: the folder `course-copilot/`, a short `AGENTS.md` that tells AI assistants where the index is, and a hidden settings file, `.claude/settings.json`, that offers this plugin to anyone they share the folder with. Their files stay as they are.

Then ask one question: whether this is right and you should go ahead. If they correct something, change it and go ahead; show the outline again only if much of it changed.

## 4. Set it up

When they agree, do all of this without stopping to ask:

1. `course init . --title "<title>" --preset semester`, or the closest preset. If the result has `to_merge`, a file was already there: add the text it gives to `course-copilot/AGENTS.md`, keeping what is there, and offer to add the lines for the user's own `AGENTS.md`.
2. In `course.yaml`, set `types` to the kinds this course has (see the `course-settings` skill), and `materials` to the folders and files of the course (`.` for the whole folder).
3. `course add --from <plan>`, once, with everything in the outline (its `--help` shows the plan's form). Each item has its `type` and its `source`, as a path from the user's folder. Give `when`, `topics` and required metadata such as `objectives` only where the material states them; do not invent them. Keep the plan in a temporary folder, never beside the user's files.
4. `course materials done <file or folder>...` for everything set aside in step 2.
5. `course validate`, and fix any errors. Warnings about fields the material does not state, and links to things outside the folder, are true gaps: leave them.

## 5. Note how it is taught

Still without questions, from the files. If the course was learned before, do only the parts that are missing.

1. **`context.md`**, in the sections of `course conventions --section "A course's context"`, with the course's details in its metadata block. If the syllabus is from a term that is over, say so under "Sources and gaps" and leave out `starts`, rather than carry old dates forward.
2. **`style.md`**, by "Capture the style" in the `start-course` skill.
3. **What each piece of work checks**: read every quiz, assignment, project and exam in `text/`, question by question, and write its `covers` field in its metadata block (`course conventions --section "The outline"` gives the form). Judge from the question itself, against the objectives `course outline --meta` lists, not from the week it is in. Skip a retake that repeats its exam. Then run `course coverage`, and fix the ids it does not know.
4. **How students did**, if there are grades or student work: `course add resource "How students did" --unit "Course-wide"`, and write in that file what they show: how scores were spread for each piece of work, which questions and topics were missed most and the usual mistakes, and what to change next time. Say how many students and which term it rests on, and link the files it is drawn from. Findings only, not rows of scores or copies of answers; for those, open the originals. Read all of the scores; of the student work, read enough to see what repeats, and say how much you read.

## 6. Report, then ask

Run `course materials list` and `course validate` once more: nothing should be `new`. Then tell the user, briefly:

- what the outline holds, by unit, and what is waiting for something from them, and for what
- what you learned about how they teach, in three or four points, and how students did, if there was anything to go on
- weeks or outcomes with nothing for them, and what is taught but never checked, from `course coverage`
- that they can go on editing and moving their files in their usual programs: the index keeps up by itself

Now ask what the files could not tell you, at most three questions in one message: usually who takes the course and what they already know, which term it is being prepared for, and what they want to change. Write the answers in `context.md` and `style.md`. Do not commit unless asked.
