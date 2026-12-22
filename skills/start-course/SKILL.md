---
name: start-course
description: Set up a course from the beginning, either by importing an existing course from whatever files, links or connected services hold it, or by creating a new one through a short interview, optionally modelled on an existing course or other material. Use when the user wants to start, create, set up, import, migrate or convert a course, has just installed the tool, or asks for course help in a folder that is not yet a course repo.
---

# Course onboarding

The course is the user's own files. Onboarding adds one folder beside them, `course-copilot/`, which holds an index of those files and what to know to work on them; from then on both the user and you work on the files themselves.

Onboarding ends when that folder exists, its format is agreed, `context.md` describes the course and gives its details, its style is in `style.md`, and the user's files are indexed or the course is outlined. It does not write new teaching content; the `draft-content` skill does that afterwards.

The questions below assume a university course, which is what most users build. If this one is something else, such as a workshop or a self-paced course, ask what takes the place of the term, credits and grading, and choose the preset that fits.

## See where things stand

Onboarding can be interrupted and picked up later. Its progress is in the repo, so check before asking anything. When a session opens in a course, you are told where it stands; `course status` says the same at any time, including which sections of `context.md` and `style.md` are still empty.

- No `course.yaml` here or above: nothing has been done. Start at step 1.
- `course.yaml` exists but `context.md` still holds only comments: the format is set, the interview is not finished.
- `course outline` is empty: nothing has been imported or outlined yet.
- `style.md` still holds only comments: the style has not been captured.
- Files carry `pending` in their metadata (`course outline --meta`): those items are still waiting to be brought in.

Do only what is missing, and say what you found already done.

## Where the course lives

The course is made in the folder this session was opened in, inside a folder of its own there, `course-copilot/`. Everything else in the folder is the user's: onboarding reads it where it is, and moves, renames and changes nothing. Before creating anything, look at the folder:

- The folder where the user keeps this course's files: right. Say, before creating anything, that their files stay as they are and that one folder, `course-copilot/`, will be added, with a one-paragraph `AGENTS.md` that tells other AI assistants where the index is, and a hidden settings file, `.claude/settings.json`, that offers this plugin to anyone they share the folder with. Suggest they keep the folder somewhere with version history, such as OneDrive or Google Drive, since later work changes files there and there is no undo here.
- Empty: right for a course made from nothing, or one whose material is online.
- Anything wider, such as a home, documents or downloads folder, or one holding several courses, and anything unrelated, such as another project: do not create the course here. Ask the user to open a new session in the folder for this one course, or in a new empty folder. Nothing is lost by it, since nothing has been created yet.

A folder like this often holds what is not for the course: grades, student work, old terms. List what is at its top by name only, ask which folders and files belong to the course, and read nothing in the others. Write the ones agreed on under `materials` in `course.yaml` (`materials: [Lectures, Labs, Syllabus.docx]`; `.` for all of it). New files there are pointed out in later sessions.

Never write a plan, a scratch file or a converted copy beside the user's files; use a temporary folder. Nothing stops a change to one of their files, and it is their only copy, so ask before changing one.

The paths in these skills, such as `text/` and `style.md`, are in `course-copilot/`. `course` commands can be run from the user's folder.

## Starting the repo

`course init . --title "<title>" --preset <name>` writes a starting format. The presets are `semester` (lectures, labs and assignments, used when `--preset` is left out), `self-paced` (lessons and quizzes) and `workshop` (sessions and exercises). Each writes `course.yaml`, `AGENTS.md`, `context.md`, `style.md` and an empty outline. A preset is only a starting point; change anything (see the `course-settings` skill).

- **An institution's policies and dates** are never written from memory: take them from what the user gives or the institution publishes, or leave them as gaps for the user to supply.
- **A folder that already holds files** is safe: only `course-copilot/`, a short `AGENTS.md` and the hidden `.claude/settings.json` are added. If the result has `to_merge`, a file was already there. For `AGENTS.md` in `course-copilot/`, add the text given, keeping what the file already says, because agents read it for this course's rules. For `../AGENTS.md`, the user's own, offer to add the lines given; without them only this plugin knows where the index is.

## Following a model course

When the user wants a course shaped like one they already have or admire:

1. Find it in the reference library (`list_references`; see the `find-references` skill). If the library does not hold it, read the user's copy of it where it is, with `course convert` for files that are not markdown.
2. Read its profile and outline (`get_course`, documents `profile` and `outline`), and a few of its pieces in full (`read_file`).
3. Work out its format: how it is divided, the kinds of piece it has, and the recurring sections within each kind.
4. Propose `types`, named after the conventions' kinds where they fit, the sections of each that differ from the conventions (for `style.md`), and units for the outline, and confirm with the user before writing them.

Copy the format, not the content.

## 1. Sort what the user has by role

Everything the user gives you, whether a file, a folder, a link or something in a connected service, plays one of three roles. Ask which, for each thing; do not guess between the first two.

| Role | What happens to it |
|---|---|
| The course itself | Each file is indexed where it is: its text goes in `text/`, linked to the file, and it gets a place in the outline. |
| A model to follow | Read from the reference library if it holds it, otherwise where it is. Its format is copied; its content is not. |
| Subject material, such as a textbook or papers | Read from the reference library if it holds it, otherwise where it is, when writing needs it. It is not copied into the course. |

If the user has a course to bring in, follow "Import an existing course". Otherwise follow "Create a new course".

## 2. Read the material, whatever form it is in

Material can be in any format and live anywhere. Treat every item in one of three ways, and decide which before importing anything:

1. **The tool converts it.** Markdown, text, HTML, PDF, PowerPoint and Word files (and EPUB, for reading). Pass the file to the tool; it converts it and links the text to the file.
2. **You can read it, the tool cannot.** A document in a connected service, a page behind a login you have a tool for, a scan or picture you can look at, text the user pastes. You are the converter: write its content out as markdown and pass that to the tool with the URL it came from (`--origin`, or `url` on the item in a plan), never with what read it. Transcribe; do not summarise, tidy or improve. Where something could not be carried over, say so in place with a comment, for example `<!-- not carried over: two figures and an embedded video -->`.
3. **Nobody can read it yet.** No access, a format with no reader, a recording with no transcript. (A recording with a caption file is readable: the tool converts SRT and WebVTT, linked to the recording by its URL; see the `plan-outline` skill.) Never drop it. Create a stub for it that records where it is and what is needed (`url` and `pending`), so the outline is complete and the gap is visible.

Rules that hold throughout:

- Show the inventory before acting: each item, its role, which of the three ways applies, and what it will become. Nothing is skipped silently.
- Use whatever tools and connectors this session has; this skill does not name any. If something is unreachable, say what would make it readable (connecting a service, exporting files, sharing access) and let the user choose between that and a stub.
- Do not ask the user to convert by hand anything you can read yourself.
- To read a file that informs the course but is not a content file, such as an old syllabus, use `course convert <file>`.
- Know what you can see. A PDF or a picture you can look at as well as read. A slide deck or Word file reaches you only as converted text, with its pictures saved separately, so anything drawn on a slide from shapes is invisible until there is a PDF of it. When how something looks matters, make the PDF (`course convert <file> --pdf <path>`) or ask for one.

## Capture the style

`style.md` records how this instructor writes and teaches, so that later work sounds like them. Fill it in once there is something to learn the style from; both paths below say when.

1. Learn it only from material the instructor wrote: their imported course, their own earlier course (in the library or as they give it), or what they tell you. Someone else's course used as a model gives structure and teaching moves, never a voice to imitate.
2. Read a sample in full, not everything: two or three pieces of each content type, from different parts of the term.
3. Look as well as read. Converted text loses how slides and handouts look, and much of an instructor's style is there: how full a slide is, how figures are drawn and labelled, how equations and code are set. Look at three to five pages of the originals. You can look at a PDF page directly; a slide deck or Word file can only be looked at through a PDF of it. Make one with `course convert <file> --pdf <scratch path>` for two or three representative decks; if that reports LibreOffice is not installed, ask the user to export them as PDF instead.
4. Write the rules under the guide's headings. Each rule is something you saw more than once (or marked "seen once" where the course has only one piece of that kind), stated so it can be checked ("defines a term only after an example that needs it"), with the file it was seen in.
5. Add exemplars: two or three short excerpts per content type, copied exactly, each followed by a link to its entry in `text/`. For material in the library, give the reference id and its `source` link in place of a link.
6. Show the guide to the user and ask what is wrong or missing. What the instructor says outranks what you inferred; mark those rules as theirs.

If there is nothing of the instructor's to read, ask the tone questions from the interview, write those answers as rules marked as stated by the instructor, and leave the exemplars for when the first pieces are written.

## Import an existing course

1. **Inventory.** List what there is by kind: lectures, labs, assignments, readings, exams, syllabus, schedule. Note anything that does not belong to one teaching unit.
2. **Work out the format** from the material, not from a preset: how the course is divided (weeks, units, modules), what kinds of piece it has, and which sections recur within each kind. Propose the units of the outline, `types`, and for each type the sections it has where they differ from the conventions (`course conventions --section "Kinds of file"`), and get the user's agreement before creating anything.
3. **Create the repo.** `course init . --title "<title>" --preset semester` (or the closest preset), then change `course.yaml` to the agreed types, naming them after the kinds in `course conventions --section "Kinds of file"` where one fits (a slide deck is `slides`, whatever it is called; notes for a class are `lecture`), and list under "Kinds of file" in `style.md` only the kinds whose sections differ from the conventions' (see the `course-settings` skill).
4. **List the user's folders.** Write the ones they agreed on under `materials` in `course.yaml`. Nothing is copied: their files are indexed where they are.
5. **Import the content in one call** with `course add --from <plan>` (its `--help` shows the plan's form): each item names its `type` and the `source` file its text comes from, where it is in the user's folder (paths are from the folder the command runs in). Material you wrote out yourself is a `source` in a scratch folder with its `url`, and gets a small `.link.md` file in the course's `sources/` saying where it is; what could not be read is an item with a `title`, its `url` if it has one, and `pending` saying what is needed. Give `when`, `topics` and required metadata such as `objectives` only where the material states them; do not invent them.
6. **Stubs for the rest.** What could not be brought in yet is a stub with `pending` and, if it is online, `url` (step 2). Metadata and text say where material came from, never how you fetched or converted it: no connector, browser or tool names, in comments either.
7. **The course-wide documents.** Index the syllabus, schedule, policies and guides like the rest, as types `syllabus` (policies too), `schedule`, `overview` and `resource`, under a unit "Course-wide" placed first. Record what they state as facts (institution, code, term, first day as `starts`, weeks, grading, tools) in the metadata block of `context.md`, in the reference library's fields. If the syllabus is from an earlier term, take its dates from the user instead, and ask whether the rest, such as grading, still holds. If the user wants a new one for the coming term, it is a new file in their folder (see the `draft-content` skill).
8. **Describe the course.** Fill in `context.md`, in the profile's sections (`course conventions --section "A course's context"`: description, at a glance, learning outcomes, schedule, units, works used, audience and tone, sources and gaps), from the syllabus and the material, and ask the user to correct it.
9. **Capture the style** from the imported material (see above).
10. **Check and report.** Run `course materials list`: anything `new` is in the user's course folders and was not used, so bring it in, or say what it is and mark it with `course materials done`. Tell the user they can go on editing their files where they are, in their usual programs, and the index keeps up by itself. Run `course validate`. Fix any errors. Expect warnings for required fields the material did not state and for links that pointed outside what was imported; leave them, since they are true gaps, and include them in the report. Then tell the user what came in, which items are stubs and what each needs, which imported files do not have the sections their kind has, and which weeks or outcomes have nothing.

For a few loose files, `course adopt <file or folder>... --type <type>` does the same without a plan (see the `plan-outline` skill).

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
5. **Write what the interview decided.** In `course-copilot/`: `context.md`, with the course's details in its metadata block (code, term, level, weeks, assessments, grading, `starts` and the rest the interview gave); the term's dates and meeting days in `text/calendar.md`, if known (see the `course-settings` skill); and the overview at the top of `index.md`. In the user's folder, once they agree on the format, usually Word: the syllabus, leaving required institutional language as marked gaps for the user to supply, and the schedule, one row per week, with each meeting's date from `course calendar`. Index both (`course adopt <file> --type syllabus --unit "Course-wide"`, and `--type schedule`), and list the folders they are in under `materials` (`materials: [.]` for a folder that is all this course's). The `draft-content` skill says how to write a file there.
6. **Capture the style** (see above): from the instructor's own earlier material if they gave any, otherwise from their answers.
7. **Outline the term.** Propose its units week by week in the course's own vocabulary, with when each piece happens, with a short table showing, for each outcome, where it is taught and where it is assessed. An outcome with either column empty is a gap to fix before going on. When the user agrees, create it in one call (see the `plan-outline` skill): each piece is a placeholder until its file is written.

## Finish

Run `course validate`, then give the user a short account: what exists, what is still open (stubs, blank fields, institutional language), and one suggested next step, usually writing the first week. Do not commit unless asked.
