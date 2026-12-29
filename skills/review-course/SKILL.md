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
6. **Try to prove each finding wrong** before reporting it; what you have so far are candidates. Drop any that does not hold up, or that you cannot settle.
   - "Never taught", "never assessed" or "missing": search all of `text/` for it, under its other names too, as `course coverage` only knows what was noted, and look at the original pages or slides where it would be. Converted text misses what is drawn on them. If a file you could not read may hold it, say that under "Not checked" instead.
   - "Comes too late" or "taught twice": read both places, and check when each happens in the outline. A recap or a planned return to a topic is not a repeat.
   - "Breaks a rule" or "does not agree": find the exact words in `style.md`, the syllabus, the objective or the other file, and quote them in the finding. With no words to quote, it is not a finding.
7. **Do not report**:
   - matters of taste: another way to teach something that works as it is
   - what `context.md` or `style.md` says is meant
   - each gap in a file that is plainly unfinished; name the file once, as unfinished
   - the same problem more than once; give one finding all its places
8. **Report the findings**, highest priority first, as "Reporting" below says. Check each against the user's own file first, and say what you did not read.
9. Review changes nothing on its own. A fix the user wants is made in their own file (see the `draft-content` skill), once they agree to it. Name that file in the finding, with its text's path only where there is no other.

Read files from `text/` directly, each one once. Do not gather whole types of file into bundles to read through.

## Reporting

Number the findings in one run, highest priority first, and keep those numbers everywhere, so the user can say "fix 2".

Priority is always High, Medium or Low. **High**, to fix before teaching: students would be left stuck or misled, such as by homework that needs something not yet taught. **Medium**: gaps, overlaps, an objective nothing assesses. **Low**: style, wording, dates that do not agree.

### In the chat: the summary

With more than five findings, reply with this and no more. The full list waits until it is asked for.

```markdown
**<Course, or the part reviewed>**: <its state, in one or two sentences>

**42 findings:** 8 High, 17 Medium, 17 Low

**Fix first**
1. **Homework 1 asks for something you haven't taught**: an outer join, in question 4. [Homework 1](homeworks/Homework%201.docx)
2. ...

**Not checked:** <in one sentence>

<an offer: start fixing, or see the full list, here or as a page>
```

- "Fix first" is the top findings, five at most, a line each. Say only how many there are of the rest.
- With five findings or fewer, give the full list at once in place of "Fix first".

### The full list

When the user asks for it, give it where they want it: in the chat, as a page, or as a file of the kind they name.

- **In the chat**, or only some of it ("show me the High ones"), it is one table: `| # | Priority | Finding | Where | Suggested fix |`.
- **As a page**: copy `review.html`, from this skill's folder, to the session's scratch folder, and fill in the JSON block near its end; change nothing else in it. Publish it as an artifact where the app has them, and otherwise show the file. An artifact starts private to the user. Where it gives answers to a quiz or an exam, say so, so they think before sharing it.
- **As a file** they will keep, save it where they say. Never put one in their folders or in `course-copilot/` unasked: a review is a snapshot, out of date after the first fix.

In every form:

- A finding is what is wrong, in one short sentence, then why, with the evidence; where, as each file and the place in it; and one concrete fix. A sentence or two each.
- In the chat, link each file to the user's own, not its text in `course-copilot/`, unless there is no other. The link's text is the name the user knows it by; its address is the path from the folder the session is in, with `/` between folders and `%20` for a space. A link opens the file, not a place in it, so write the question, slide or page after it. Where the app does not open such links, and on a page, give the path or name instead.
- Say what was not checked, and leave that out if everything was. Never add findings to fill the list.

When the user says something was meant, such as a topic left out on purpose, offer to note it in `context.md` (or `style.md`, where it is about how they write or teach), and do not report it again.
