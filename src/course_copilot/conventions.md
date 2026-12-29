# Conventions

The words and forms every course uses, so that courses read the same way, compare with each other and with
the courses in the reference library, and an agent knows what a file is from its name and type. The tool
checks only the mechanics (metadata blocks, the outline's form, links); everything here is a convention, and a
course that does something differently says so in its own `context.md` or `style.md`, which win.

`course conventions` prints this file; `course conventions --section "<heading>"` prints one section of it.

## Details on every course

Fields in the metadata block at the top of `context.md`, beside `type: context`. Record only what the course's own documents or the instructor say; leave a field out
rather than guess. The reference library describes its courses with the same fields, so a course can be put beside
the ones it is modelled on.

| Field | What it holds | Examples |
|---|---|---|
| `institution` | The institution's short, usual name | `MIT`, `Stanford`, `Example U` |
| `code` | The course code as the institution writes it; a course listed under two codes gives both, as a list, lead first | `18.05`, `CS 106A`, `[15-445, 15-645]` |
| `term` | The term it is taught, season then year | `Spring 2027`, `Fall 2026` |
| `level` | One of: `introductory`, `undergraduate`, `graduate`, `professional`; a course the institution opens to two levels gives both, as a list | `undergraduate`, `[undergraduate, graduate]` |
| `subject` | Broad subjects, as a list, lowercase | `[probability, statistics]` |
| `format` | How it is taught: `in-person`, `online`, `hybrid`, `self-paced` | `online` |
| `weeks` | Teaching weeks, not counting an exam week | `16` |
| `assessments` | What is graded, as a list of: `homework`, `quiz`, `lab`, `project`, `midterm`, `final`, `presentation`, `participation` | `[homework, project, midterm, final]` |
| `prerequisites` | Required courses, as a list, codes as the institution writes them | `[CS 210]` |
| `instructors` | The instructors, lead first, as a list | `[Dana Reyes]` |
| `grading` | The share of the final grade by kind of work, as whole percents, keyed by the words of `assessments` | `{homework: 50, midterm: 20, final: 30}` |
| `tools` | The software students work in, as a list, lowercase, by its usual name | `[mysql, mongodb, neo4j]` |
| `starts` | The first teaching day, as a date | `2027-01-19` |

- **grading** is the course's own split, added up by kind: a Project 1 at 15% and a Project 2 at 5% are
  `project: 20`. The kinds add to 100, or the field is left out. Extra credit, dropped scores and rules such as "a
  higher final replaces the midterm" go in `context.md`, under "At a glance".
- **tools** is what the work is done in: database systems, languages and frameworks; not where it is handed in or
  discussed (Gradescope, Ed, Piazza), and not editors. Use the usual full name, which searches match: `postgresql`, not
  `postgres`; `mongodb`, not `mongo`; `c++`, not `cpp`; `go`, not `golang`; `python`, not `python3`.
- **level**, when the course's pages do not state it, comes from the institution's catalogue or its published
  course-numbering rules (for example, 400–499 are upper-level undergraduate and graduate courses), never from the number
  alone. Say which in `context.md`.
- **starts** is left out for a self-paced course. With it, `course outline` gives each dated `when` its week too.

## A course's context

`context.md`, read first: what the course is and how it runs. It has the sections of a course's profile in the
reference library, in this order. Leave out a section there is nothing for yet, and say so under "Sources and gaps";
never fill one by guessing.

```markdown
# Context: CS 340 Database Systems (Example U, Spring 2027)

## Description
3–5 sentences: what the course covers, for whom, its approach. Link the file that states it: [syllabus](text/syllabus.md).

## At a glance
- Length: 16 weeks
- Sessions: weekly lecture videos, office hours
- Format: online
- Prerequisites: CS 210
- Textbook: Optional: [Garcia-Molina et al., 2nd ed.](ref:garcia-molina-database-systems-2e)
- Grading: assignment quizzes 10%, exams 30%, MPs 40%, project 20%
- Assessments: 13 assignment quizzes, 3 exams, 5 machine problems, a project
- Instructor: Dana Reyes
- Tools: MySQL, MongoDB, Neo4j
- Policies: collaboration, late work, AI use, as the syllabus states them

## Learning outcomes
As the course states them, or as the instructor agrees them, each an observable action.

## Schedule
| Week | Dates | Topics | Readings | Due |
|---|---|---|---|---|
One row per week; each cell links to the file that covers it.

## Units
The course's units, under the same names as in the outline, each with what it covers.

## Teaching style
One line pointing at [style.md](style.md).

## Works used
- Optional: [Garcia-Molina et al., 2nd ed.](ref:garcia-molina-database-systems-2e), the syllabus's textbook
Every work the course names, one item each, starting with exactly one of `Required:`, `Optional:` or `Cited:`.

## Audience and tone
Who takes it and what they come for; how the course speaks to them; conventions it keeps (notation, languages).

## Sources and gaps
Where this was written from, what is still unknown or undecided, and where two of the course's documents disagree.
```

## A course's teaching style

`style.md`, read before writing anything: how the course is taught and written, so new material sounds like the
rest. It has the sections of a teaching style in the reference library, then the course's exemplars, then the kinds
of file it builds differently from "Kinds of file" below.

```markdown
# Style: CS 340 Database Systems

What it is drawn from: the instructor's own material, their answers, or both.

## Lectures
How a lecture opens, the order of its moves (example before rule, intuition before definition) and how it closes.
## Recurring devices
Running examples, demos, whiteboard work, questions put to the class, exercises in lecture.
## Slides
Density, how builds reveal a slide, how code and data are shown, recap and preview slides.
## Assignments
How a spec is laid out, what starter code gives, how work is tested and graded, how each ties to lectures.
## Sections
The shape of a section, recitation or lab, and its kinds of exercise.
## Voice
Tone, the course's own terms and phrasings, how it treats common mistakes.
## Exemplars
Two or three short excerpts for each kind of file, copied exactly, each followed by a link to its file.
## Kinds of file
Only the kinds this course builds differently from the conventions: the kind, then its sections in order.
```

Each point is one bullet: one claim, how widely it holds, and a link to a file that shows it. Learn it only from
material the instructor wrote or from what they say; never generalize from one page, and do not judge ("engaging",
"clear").

## Kinds of file

A course's types are named after the roles files have in the reference library, so a course's labs and the
library's labs are found with the same word: use one of these where it fits, and another name only where none does.
Every course has the types `overview`, `syllabus`, `schedule`, `resource` and `missing` without declaring them, and two for
the index's own notes: the term's dates are `calendar`, and borrowed material's sources `credits`.

A new entry starts as its heading and metadata block. Write the file with the sections its kind has here, in this order,
unless `style.md` gives the kind other sections. A kind whose sections end in Sources lists each reference used
there (its id, title and where in it) as well as in its `references` metadata.

### Overview
The course's home or about page, or the page that opens a week or unit.

### Syllabus
What the course is and its rules: policies, grading, textbooks. A page of policies alone is this too.

### Schedule
The dates of sessions and deadlines, as students see them. (`calendar` is the term's dates as the tool reads them.)

### Missing
A record of material the course points to but does not have and is not waiting for, such as recordings only enrolled
students can open: what it is, where, and why. Material still to be brought in is a stub of its own kind, with `pending`.

### Lecture
Notes or a script for one class session.
- **Before class**: reading or preparation students do first.
- **Agenda**: the segments of the session with rough timings.
- **Key ideas**: teach each objective, with examples.
- **In-class activity**: what students do during the session.
- **Sources**

### Slides
A deck, kept as the original (in a course, wherever the instructor keeps it; in a reference, under `raw/`) with its text in `text/`, one `## Slide N` section per slide (`## Page N` where it is a PDF).

### Notes
Lecture notes or a course reader written by the staff.
- **Overview**: what the notes cover and where they sit in the course.
- **Sections**: one heading per idea, each with its definitions, examples and figures.
- **Summary**
- **Sources**

### Lesson
A self-paced lesson, read rather than heard.
- **Why this matters**: one or two sentences on what the learner gains.
- **Explanation**: teach each objective, with a worked example.
- **Practice**: an exercise the learner does on their own.
- **Recap**: tie back to the objectives.
- **Sources**

### Reading
A reading the course holds itself; a work that exists apart from the course is a reference, linked by id instead.
- **Why read this**: what to look for.
- **The reading**
- **Questions**: what the reader should be able to answer afterwards.
- **Sources**

### Recitation
A section, recitation or tutorial worksheet.
- **Goal**
- **Warm-up**
- **Problems**: each with how long it should take.
- **Wrap-up**

### Lab
- **Goal**: what students will have built or found by the end.
- **Setup**: data, software and files needed.
- **Steps**: numbered tasks, each with a way to check it worked.
- **What to hand in**

### Assignment
Homework: its spec, with starter files under `media/`.
- **Task**
- **Requirements**
- **Grading**: how the points are awarded.
- **Submission**: what to submit, where and in what format.

### Project
A multi-week project.
- **Overview**: what students build and why.
- **Milestones**: each with what is due and when.
- **Requirements**
- **Grading**
- **Submission**

### Quiz
A short graded or practice check; a test sat in class is an exam, even where the course calls it a quiz.
- **Questions**: at least one per objective being checked.
- **Answers**: the answer and a one-line explanation for each question.

### Exam
An exam or exam information page.
- **Instructions**: time allowed, what may be used, how answers are given.
- **Questions**: each with its points.
- **Answers**: kept in the exam's solution file, listed under it in the outline.

### Solution
Solutions to a worksheet, assignment, quiz or exam, listed under it in the outline.
- **Answers**: one heading per question, as the original numbers them, with the answer and why.

### Session
A workshop session.
- **Outcome**: what participants can do when this session ends.
- **Talk track**: the points to make, in order.
- **Demo**: what to show live, step by step.
- **Sources**

### Exercise
A workshop exercise.
- **Task**
- **Setup**
- **Steps**
- **Debrief**: questions to discuss once participants finish.

### Video
A recorded lecture: its transcript, from captions, in sections headed by their start time ("## 12:10"), each with a
link that plays from there; the recording is under `media/` or linked where it is hosted. Above the transcript, an
"## Outline" lets a reader skim: one bullet per part, in time order, roughly one per 4–8 minutes, each opening with
the transcript section it starts in and ending with the slides it shows:
`- [12:10](#12-10) SELECT with LIMIT, slides [pp. 14-18](<lecture-2-slides.md#page-14>)`.
Turns may be marked by role where the captions change speaker: `**Lecturer:**`, `**Student:**`, `**Guest (Name,
Affiliation):**`, `**Unclear:**`. A student is never named.
Automatic captions (YouTube's, say) have their misheard words corrected: technical terms and names against the slides,
and everyday words where the sentence makes plain what was said ("third tenant" for "third tenet"). Each fix
replaces at most three words; filler, grammar and phrasing stay as spoken, anything uncertain is left, and the
transcript says it was corrected. It is not an exact transcript, but it reads better than the host's captions.

### Resource
A guide to the course's tools, setup or rules: software setup, a style guide for students' code, a dataset's description.

## The outline

The `## Contents` of `index.md`, in the same form as a course's outline in the reference library; `course outline`
gives it as data and `course organize` takes it back.

- **Units** are the course's own, as `context.md`'s "Units" names them, with a "Course-wide" unit first for the
  syllabus, schedule, policies, guides and anything that belongs to no unit. A self-paced course's modules are its units.
- **Every file is placed.** What goes with a file is listed under it: a solution under its assignment, a walk-through
  under its problem, a retake under its exam. A file may be listed again in another unit.
- **No item has a title**: the outline shows each file's own first heading. A heading changed in `text/` stays until
  the instructor's file is given another title itself.
  Only parts of one paged file (`parts`, by the page each starts on) have titles.
- **when**, in the course's numbering: `session N`, `week N`, `week N Wed`, `week N Wed 23:59`, a date
  (`2027-01-24`, `2027-01-24 12:00`) or `self-paced`; other words only where none of these fit.
  `optional: true` and `track: <name>` (one of parallel versions) where the course says so.
- **assessment**, on what is handed in or sat, one fact to a field and each only as the course states it:
  `kind` (its word in the course's `assessments`), `released`, `due`, `graded`, `points`, `submit` (where),
  `time_limit`, `attempts` or `unlimited_attempts`, `graded_on` (what earns the credit, such as completion),
  `grader` (who or what grades it), `extra_credit`. `weight` is the item's own percent of the final grade; where the
  course states only what all work of a kind counts, leave it out, as `grading` has that. `weight_of` names the file a
  weight is a share of, when it is not the final grade. A retake has `retry_of`, the file it retakes, and `score_cap`.
  `course validate` says how each is written.
  What is said of graded work goes here, not beside it in the file's metadata.
- **covers**, in the metadata of whatever checks students' learning (a quiz, assignment, exam, project or lab): the id of
  each file whose objectives it checks, with the questions that do, each a few words saying what the student does.
  `course coverage` joins it to the `objectives` of those files. Name only what a question truly needs; list each id
  under the lecture that teaches it, not also under those that mention it. An introduction counts too, where a question meets one of its own objectives. Change it when the questions change.
  ```yaml
  covers:
    lecture-4-joins: ["Q1: read the result of an outer join", "Q3: write a join of three tables"]
  ```
- **topics**: what a unit teaches, three to six words, lowercase, in the words the subject's courses share rather than
  the unit's title (`topics: [functional dependencies, normalization, bcnf]`). On the unit by default; on its items
  where a unit is too broad to tag well. The library's `find_topic` tool lists the words its courses use; prefer those.
  The "Course-wide" unit has none.

## Names and titles

- **A name says what a file is.** `hw3-aggregation.md`, `lecture-3-notes.md`, `week-2-overview.md`; never
  `README-2.md`, `part2.md` or `solution.md`, which say nothing once they sit among a course's files. A file's id is
  its name, and never changes once other files link to it.
- **A title says what a file is**, as a reader would look for it: "Lecture 3: Aggregates", "Assignment 2 solutions";
  never only a file's name (`topic03_aggregates`).
- **One home for each thing.** A lecture's words live in one file; one copy of each piece of code or data, under
  `media/`, linked from wherever it is used.

## Links

- Between a course's files, ordinary relative links (`[HW2](hw2-joins.md)` between files in `text/`), and to one page
  of a paged file `<lecture-2-slides.md#page-14>`. Every link is checked by `course validate`.
- Where a file refers to another in words ("as in HW2", "see the slides"), put the link around those words, on the
  page that says it; keep no separate list of such links. In the text of an instructor's file, only the file can be given one.
- To the reference library, by id: `[Lohr, ch. 2](ref:lohr-sampling-3e)`, and list the id in the file's
  `references` metadata.
- Pictures taken from the instructor's files are under `media/`. A picture from a reference that goes into one of their
  files has its source recorded in `text/credits.md`.

## Material not yet in the course

Nothing is left as an invisible gap. What could not be brought in yet (a document behind a sign-in, a recording with
no captions, a file in a format nothing reads) is a file of its own, a stub whose metadata says what is needed,
`pending: <what is needed>`, and where it is online, `url: <its URL>`, if it is; anywhere else it is, its text says.
It is placed in the outline like any other file, and `course outline --meta` lists every stub.

## Where material came from

A file says where it came from in the same fields as the reference library's: `url`, where it is online (never a
path on someone's computer), and `original`, the file it was made from, linked from it: in a course,
wherever the instructor keeps it, beside the course's own folder (`../../Week 3/lecture-3.pptx`); in a reference, under
`raw/`. Material that is only online has a small file, `<name>.link.md`, with the same `url`, under the course's `sources/`
unless the instructor moves it. Never how it was fetched or converted: no tool, connector, browser or converter is
named in a file's metadata, its text or its comments. What a reader needs to know about the text itself is said
about the text: "Transcript: automatic captions, misheard words corrected", or "Pictures and layout are only in the
original".

## The instructor's own files

The instructor's files are the course. They are in folders of the instructor's own making, edited in the programs they
use, and new work is written there too, by whoever writes it. `course-copilot/`, in the same folder, is the index of them
and what to know to work on them. Where the two disagree, the file is right.

- A text file made from one of theirs has two parts. Its **text** is what the file says, made again whenever the file
  changes, so nothing is written there. Its **metadata** is what the course notes about the file, and is kept.
- Nothing renames, moves, tidies or rewrites a file of theirs unless they ask.
- Which of their folders belong to the course is listed under `materials` in `course.yaml`, once they have said so; the
  others are not looked through.
- What each file was like when it was indexed is kept in `.imported.json`, written only by `course`.
- `calendar.md` and `credits.md` are the course's own notes, with no file behind them.

## Planned work

A text file with nothing under its heading is a placeholder: a slot in the outline for something not written yet. Like a
stub, it does not need its required fields until it has content. When the file is written, in the instructor's folder,
`course adopt <file> --for <id>` makes the slot that file's entry.
