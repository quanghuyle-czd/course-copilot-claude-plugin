---
name: course-onboarding
description: Set up a course from the beginning, either by importing an existing course from whatever files, links or connected services hold it, or by creating a new one through a short interview, optionally modelled on an existing course or other material. Use when the user wants to start, create, set up, import, migrate or convert a course, has just installed the tool, or asks for course help in a folder that is not yet a course repo.
---

# Course onboarding

Onboarding ends when the course repo exists, its format is agreed, `context.md` describes the course and `course.yaml` its details, its syllabus and schedule are in `text/` and its style is in `style.md`, and its content is either imported or outlined. It does not write new teaching content; the `draft-content` skill does that afterwards.

The questions below assume a university course, which is what most users build. If this one is something else, such as a workshop or a self-paced course, ask what takes the place of the term, credits and grading, and choose the preset that fits.

## See where things stand

Onboarding can be interrupted and picked up later. Its progress is in the repo, so check before asking anything. When a session opens in a course, you are told where it stands; `course status` says the same at any time, including which sections of `context.md` and `style.md` are still empty.

- No `course.yaml` here or above: nothing has been done. Start at step 1.
- `course.yaml` exists but `context.md` still holds only comments: the format is set, the interview is not finished.
- `course outline` is empty: nothing has been imported or outlined yet.
- `style.md` still holds only comments: the style has not been captured.
- Files carry `pending` in their metadata (`course outline --meta`): those items are still waiting to be brought in.

Do only what is missing, and say what you found already done.

## Starting the repo

`course init . --title "<title>" --preset <name>` writes a starting format. The presets are `semester` (lectures, labs and assignments, with a syllabus and schedule; used when `--preset` is left out), `self-paced` (lessons and quizzes) and `workshop` (sessions and exercises). Each writes `course.yaml`, `AGENTS.md`, `context.md`, `style.md` and its course-wide documents in `text/`, listed under a "Course-wide" unit in the outline. A preset is only a starting point; change anything (see the `course-format` skill). The new course is put under git unless it is already inside a repository; nothing is committed.

- **An institution's policies and dates** are never written from memory: take them from what the user gives or the institution publishes, or leave them as gaps for the user to supply.
- **A folder that already holds files** is safe: nothing existing is overwritten. If the result has `to_merge`, the folder already had an `AGENTS.md`; add the text given there to that file, keeping what it already says, because agents read it for this course's rules.

## Following a model course

When the user wants a course shaped like one they already have or admire:

1. Find it in the reference library (`list_references`; see the `find-references` skill). If the library does not hold it, read the user's copy of it where it is, with `course convert` for files that are not markdown.
2. Read its profile and outline (`get_course`, documents `profile` and `outline`), and a few of its pieces in full (`read_file`).
3. Work out its format: how it is divided, the kinds of piece it has, and the recurring sections within each kind.
4. Propose `types`, named after the conventions' kinds where they fit, the sections of each that differ from the conventions (for `style.md`), and units for the outline, and confirm with the user before writing them.

Copy the format, not the content.

## Where the course lives

The course is the folder this session was opened in. Every `course` command acts on the course in the current folder, so a course created anywhere else would be out of reach for the rest of the session. Before creating anything, look at the folder:

- Empty, or holding only material for this course: this is the course. Create it here with `course init .`; files already in the folder are left alone.
- Anything else, such as a home or documents folder, another project, or a folder inside another course: do not create the course here or in a subfolder. Ask the user to make a new folder for this course, put any material for it there if they like, and open a new session in that folder. Say that onboarding picks up where it left off, because its progress is kept in the course's files.

## 1. Sort what the user has by role

Everything the user gives you, whether a file, a folder, a link or something in a connected service, plays one of three roles. Ask which, for each thing; do not guess between the first two.

| Role | What happens to it |
|---|---|
| The course itself | Its material becomes the files in `text/` (with originals in `raw/` and pictures in `media/`), placed in the outline. |
| A model to follow | Read from the reference library if it holds it, otherwise where it is. Its format is copied; its content is not. |
| Subject material, such as a textbook or papers | Read from the reference library if it holds it, otherwise where it is, when drafting needs it. It is not copied into the course. |

If the user has a course to bring in, follow "Import an existing course". Otherwise follow "Create a new course".

## 2. Read the material, whatever form it is in

Material can be in any format and live anywhere. Treat every item in one of three ways, and decide which before importing anything:

1. **The tool converts it.** Markdown, text, HTML, PDF, PowerPoint and Word files (and EPUB, for reading). Pass the file to the tool; it converts it and keeps the original.
2. **You can read it, the tool cannot.** A document in a connected service, a page behind a login you have a tool for, a scan or picture you can look at, text the user pastes. You are the converter: write its content out as markdown and pass that to the tool with where it came from and what read it (`--origin`, `--via`, or `imported: {from, by}` in a plan). Transcribe; do not summarise, tidy or improve. Where something could not be carried over, say so in place with a comment, for example `<!-- not carried over: two figures and an embedded video -->`.
3. **Nobody can read it yet.** No access, a format with no reader, a recording with no transcript. (A recording with a caption file is readable: the tool converts SRT and WebVTT, linked to the recording by its URL; see the `course-outline` skill.) Never drop it. Create a stub for it that records where it is and what is needed (`imported: {from, pending}`), so the outline is complete and the gap is visible.

Rules that hold throughout:

- Show the inventory before acting: each item, its role, which of the three ways applies, and what it will become. Nothing is skipped silently.
- Use whatever tools and connectors this session has; this skill does not name any. If something is unreachable, say what would make it readable (connecting a service, exporting files, sharing access) and let the user choose between that and a stub.
- Notes on particular platforms are under `sources/` in this skill's folder: what each one shows, how to read it without changing anything, and how it maps to a course. Read the matching one before starting. So far: `sources/coursera.md`.
- Do not ask the user to convert by hand anything you can read yourself.
- To read a file that informs the course but is not a content file, such as an old syllabus, use `course convert <file>`.
- Know what you can see. A PDF or a picture you can look at as well as read. A slide deck or Word file reaches you only as converted text, with its pictures saved separately, so anything drawn on a slide from shapes is invisible until there is a PDF of it. When how something looks matters, make the PDF (`course convert <file> --pdf <path>`) or ask for one.

## Capture the style

`style.md` records how this instructor writes and teaches, so that later drafts sound like them. Fill it in once there is something to learn the style from; both paths below say when.

1. Learn it only from material the instructor wrote: their imported course, their own earlier course (in the library or as they give it), or what they tell you. Someone else's course used as a model gives structure and teaching moves, never a voice to imitate.
2. Read a sample in full, not everything: two or three pieces of each content type, from different parts of the term.
3. Look as well as read. Converted text loses how slides and handouts look, and much of an instructor's style is there: how full a slide is, how figures are drawn and labelled, how equations and code are set. Look at three to five pages of the originals. You can look at a PDF page directly; a slide deck or Word file can only be looked at through a PDF of it. Make one with `course convert <file> --pdf <scratch path>` for two or three representative decks; if that reports LibreOffice is not installed, ask the user to export them as PDF instead.
4. Write the rules under the guide's headings. Each rule is something you saw more than once, stated so it can be checked ("defines a term only after an example that needs it"), with the file it was seen in.
5. Add exemplars: two or three short excerpts per content type, copied exactly, each followed by a link to its file. For material in the library, give the reference id and its `source` link in place of a link.
6. Show the guide to the user and ask what is wrong or missing. What the instructor says outranks what you inferred; mark those rules as theirs.

If there is nothing of the instructor's to read, ask the tone questions from the interview, write those answers as rules marked as stated by the instructor, and leave the exemplars for when the first drafts are approved.

## Import an existing course

1. **Inventory.** List what there is by kind: lectures, labs, assignments, readings, exams, syllabus, schedule. Note anything that does not belong to one teaching unit.
2. **Work out the format** from the material, not from a preset: how the course is divided (weeks, units, modules), what kinds of piece it has, and which sections recur within each kind. Propose the units of the outline, `types`, and for each type the sections it has where they differ from the conventions (`course conventions --section "Kinds of file"`), and get the user's agreement before creating anything.
3. **Create the repo.** `course init . --title "<title>" --preset semester` (or the closest preset), then change `course.yaml` to the agreed types, naming them after the kinds in `course conventions --section "Kinds of file"` where one fits, and list under "Kinds of file" in `style.md` only the kinds whose sections differ from the conventions' (see the `course-format` skill).
4. **Import the content in one call.** Write a plan and pass it to `course add --from <plan file>`. It is the outline `course organize` takes, with each new item naming its type and, with `source`, the file its text comes from; paths are relative to the folder the command runs in.

   ```yaml
   units:
     - title: Week 1. Sampling
       items:
         - {type: lecture, source: "Week 1/Lecture 01.pptx", title: Why we sample, when: week 1 Mon}
         - type: lab
           source: "Week 1/lab1.docx"
           items:                                # files that go with it, listed under it
             - {type: document, source: "Week 1/lab1-solutions.pdf"}
         - type: lecture                         # read through a connector and written out by you
           source: scratch/guest-talk.md
           url: "<its URL>"
         - type: assignment                      # could not be read: a stub that says why
           title: Midterm project
           url: "<its URL, if it has one>"
           pending: "<what is needed>"            # where it is, if not online, goes in its text
   ```

   A title is taken from the source when the item gives none. Add metadata the type requires, such as `objectives`, if the material states it; do not invent it. Give `when` (the course's own words, or a date) where the material says when something happens, and `topics` where it says what a unit or file teaches. The plan is checked as a whole, and nothing is created if any item is wrong. Converted files keep their original under `raw/<id>/` and their pictures under `media/<id>/`, and each result lists the pictures pulled out of it.
5. **Stubs for the rest.** Imported material goes straight into the course, not into drafts: it is the course as taught. What could not be brought in yet is a stub with `pending` and, if it is online, `url` (step 2). Metadata and text say where material came from, never how you fetched or converted it: no connector, browser or tool names, in comments either.
6. **Bring in the course-wide documents.** Read the old syllabus and schedule (`course convert`), and write them as `text/syllabus.md` and `text/schedule.md` (type `document`), which the preset already lists under "Course-wide" in the outline. Link the schedule's rows to the imported files. Record what they state as facts (institution, code, term, first day as `starts`, weeks, grading, tools) in `details` in `course.yaml`, in the reference library's fields.
7. **Describe the course.** Fill in `context.md`, in the profile's sections (`course conventions --section "A course's context"`: description, at a glance, learning outcomes, schedule, units, works used, audience and tone, sources and gaps), from the syllabus and the material, and ask the user to correct it.
8. **Capture the style** from the imported material (see above).
9. **Check and report.** Run `course validate`. Fix any errors. Expect warnings for required fields the material did not state and for links that pointed outside what was imported; leave them, since they are true gaps, and include them in the report. Then tell the user what came in, which items are stubs and what each needs, which imported files do not have the sections their kind has, and which weeks or outcomes have nothing.

For a few loose files, `course adopt <file or folder>... --type <type>` does the same without a plan (see the `course-outline` skill).

## Create a new course

1. **Read first.** If the user attached a draft syllabus, a model course or notes, read them before asking anything, so that most questions become "is this right?".
2. **Interview**, in two or three rounds, not one question at a time. Accept "decide later" for anything.
   - Identity: title, course code, level (introductory, upper-division, graduate), credits.
   - Students: who takes it and what they already know.
   - Term: how many weeks, how many sessions a week and how long, and the mix of lecture, lab, discussion or studio.
   - Outcomes: four to seven things a student can do at the end, as observable actions.
   - Assessment: the components and their weights.
   - Constraints: a required textbook, syllabus language the institution requires, the system students will see the course in.
   - Institution and term: the term's first and last days, the days the class meets, and the holidays, from the institution's published calendar or the user.
   - Teaching approach and tone.
3. **Find the model and the subject material** in the reference library (see the `find-references` skill); read what it does not hold where the user keeps it.
4. **Set the format.** `course init . --title "<title>" --preset semester`, then adjust the types and what each holds: to the model's format if there is one (see "Following a model course" above), otherwise to how the user described the term. Get the user's agreement on the format.
5. **Write what the interview decided.** `context.md`; `details` in `course.yaml` (code, term, level, weeks, assessments, grading, `starts` and the rest the interview gave); `text/syllabus.md`, leaving required institutional language as marked gaps for the user to supply; `text/schedule.md`, one row per week, with dates if the term's dates are known (write the term's dates and meeting days in `text/calendar.md` and take each meeting's date from `course calendar`; see the `course-format` skill); and the overview at the top of `index.md`.
6. **Capture the style** (see above): from the instructor's own earlier material if they gave any, otherwise from their answers.
7. **Outline the term.** Propose its units week by week in the course's own vocabulary, with when each piece happens, with a short table showing, for each outcome, where it is taught and where it is assessed. An outcome with either column empty is a gap to fix before going on. When the user agrees, create it in one call (see the `course-outline` skill).

## Finish

Run `course validate`, then give the user a short account: what exists, what is still open (stubs, blank fields, institutional language), and one suggested next step, usually drafting the first week. Do not commit unless asked.
