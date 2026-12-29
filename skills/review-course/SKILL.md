---
name: review-course
description: Review a course or part of one for gaps, ordering problems, unmet objectives and broken structure. Use when the user asks to review, audit or check the quality of course content.
---

# Course review

Review reports findings; it does not rewrite content unless the user asks.

It needs a course; where there is none, offer `start-course` instead.

The index already says what every file is, what it teaches and when it happens. Start there, and open files for a reason: to read a whole course is slow and costly, and finds little that these steps do not. For a review of one part (a unit, a lecture, an exam), or when the user asks for every file to be read, read all of that part, and use the index for the rest of the course around it.

1. **Get the index, once.** Read `context.md` and `style.md`, then run `course validate --strict` and `course outline --meta`. That outline has everything: the units in order, when each part happens, and every file's objectives and other metadata; do not also run `course outline`. `course coverage` joins what is taught to the questions that check it. The warnings are gaps: blank required fields, links to files that do not exist, files in no unit. Validation already checks every link; do not repeat that by hand.
2. **Check the structure, from the index alone.** Note what looks wrong and which file would settle it.
   - coverage: every course goal is taught somewhere, and every objective is then practised or assessed. `course coverage` lists what nothing checks; where something does, read its questions against each objective, as one objective of a lecture can be left out while the others are checked. Say which gaps matter, going by the course's goals, rather than list them all. If it says work is `without_covers`, read that work before you call anything unchecked, and offer to note what it covers
   - ordering: nothing relies on, or tests, a concept that comes later
   - overlap: the same material is not taught twice
   - missing: a file that is only a stub or a link, or a set with one absent, such as an assignment without solutions
   - consistency: the syllabus, schedule and homepage agree with the outline
3. **Read what students are graded on**: the assignments, projects and exams, with their solutions and "How students did" if there is one. A mistake here costs students most. Work out the answers rather than trusting the key, and run what can be run, such as code or a query. Where files look like versions of each other (an exam and its retry, an old copy and a new one), compare them with a script first and read only one, and what differs in the other.
4. **Open a lecture or reading only to settle a question** from steps 2 and 3: whether a term is taught before it is tested, or what a slide says that an answer contradicts. Search `text/` for the term, and read the part around it, not the file. Prefer slides to a transcript of the same lecture. For how it is taught, sample two or three files, those least like the exemplars in `style.md` going by the index, and name the rule a passage breaks.
5. **Check sources**, where files have a `references` field: every id exists in the reference library (`get_course` finds it).
6. **Report findings** most serious first, each with the file path, how you know, and a concrete suggested fix. Check each one against the user's own file before you report it. Say plainly what you did not read, and offer to read a unit closely where that could matter.
7. Review changes nothing on its own. A fix the user wants is made in their own file (see the `draft-content` skill), once they agree to it. Name that file in the finding, with its text's path only where there is no other.

Read files from `text/` directly, each one once. Do not gather whole types of file into bundles to read through.
