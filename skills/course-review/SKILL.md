---
name: course-review
description: Review a course or part of one for gaps, ordering problems, unmet objectives and broken structure. Use when the user asks to review, audit or check the quality of course content.
---

# Course review

Review reports findings; it does not rewrite content unless the user asks.

Needs a course repo (a folder with `course.yaml` at or above it; a session opened in one is told so). Outside one, stop and offer the `course-onboarding` skill rather than carrying on freehand, since nothing would check the result.

1. Run `course validate --strict` and note its errors and warnings (warnings are the gaps: blank required fields, links to files that do not exist, files in no unit of the outline), then `course outline --meta` for the outline, with when each part happens and what it teaches, and the objectives and other metadata of every file. Validation already checks every link, including those to pictures and folders and those in the homepage's own text, and warns where a file has no heading to give its title; do not repeat those checks by hand.
2. Read `context.md`, `style.md`, the homepage `index.md` and the course-wide documents (the outline's "Course-wide" unit: syllabus, schedule, policies), then the content files in outline order.
3. Check each file against its own metadata: is every objective taught, and is every objective practised or assessed? Does the body still have the sections its kind has (the conventions', or `style.md`'s where it gives the kind its own)?
4. Check across files:
   - ordering: nothing relies on a concept introduced later
   - coverage: the content together reaches the course-level outcome
   - overlap: the same material is not taught twice
   - fit: level and tone match the audience and how the course is taught in `context.md`
   - style: voice, notation, terms and the way ideas are introduced match `style.md` and its exemplars; name the rule a passage breaks
   - consistency: the syllabus, schedule and homepage overview agree with the content
5. Run `course links` to find content nothing links to. Check sources: every id in a file's `references` field exists in the reference library (`get_course` finds it), and a file that leans on outside material lists it there.
6. Report findings most serious first, each with the file path and a concrete suggested fix. Say plainly which files you did not read.
7. Review changes nothing on its own. A fix the user wants is made in a draft (see the `draft-content` skill) and accepted when they agree. List any drafts in progress (`course draft list`): they are not part of the course, so review them only if asked.
