# Importing a course from Coursera

Notes from importing a whole Coursera course: what each view shows, how to read it without changing anything, and how it maps onto a course repo. Coursera changes its site and its internal API without notice, so treat every route below as something to check before relying on it, not as a contract.

## Ground rules

The person importing is usually course staff, and the staff view is where content is edited. Nothing may change on Coursera.

- Read; never act. Open pages by address and read them. Do not click Edit, Save, Publish, Mark as completed, Start, Submit or Resume, and do not focus any text field. In the staff outline, item titles and module titles and descriptions are live text fields.
- Use only GET requests, made from inside the signed-in page. Some staff responses carry a `writeAccessToken`; never use it.
- Never copy the browser's cookies or session into a shell. Files are fetched from pre-signed links, which need no sign-in (see below).
- Do not open a graded item in the learner view: starting it may start an attempt. Graded items are read from the staff view.
- Opening pages still leaves traces: page views, and on lecture pages video progress, since videos autoplay. Pause any video the page starts, and tell the user this happens.
- Ask before opening anything in the staff view, and say which page and why.

## What the user can give you

| Source | What it holds | What it lacks |
|---|---|---|
| The **course template export** (`.xlsx`, from the staff view) | The outline: modules (weeks) with name, week, time estimate, learning objectives and their ids; lessons; items with type, name, time estimate, "content exists?" and item id. Course title and description. | All content. The "link to content" column is always empty in an export. |
| The **learner view** (`/learn/<slug>/...`) | Readings, lecture videos with captions in many languages, slides and other lecture files, reading attachments. | Graded items (an attempt must start), answers. |
| The **staff view** (`/teach/<slug>/...`) | Everything, including graded items with correct answers and feedback. | Nothing, but it is the editor: highest risk. |

Start from the export: it gives the structure, the ids that every later page and call uses, and the time estimates.

## The export

The sheet named "FOR IMPORT" is a vertical layout, read row by row:

- `Title`, `Description`: the course.
- `Module` row, then `***Name` (often "Week N Topic"), `**Description` (a placeholder unless written), `Week`, `Time estimate` (`HH:MM:SS`), `**Module ID`, then `**Learning objectives` followed by one row per objective with its id in column B.
- `Lesson` row, then `***Name`, `**Lesson ID`, then an `Items` header and one row per item: type (column A), name (B), time estimate (C), content exists (D), link (E, empty), include in import (F), linked (G), item id (H).

Item types seen: Video, Reading, Assignment, Practice assignment, Ungraded Plugin. The "Ranges" sheet lists every type Coursera allows (Quiz, Discussion Prompt, Programming, Peer Review, Ungraded Lab, App Item and others); handle any of them, mapping unknown ones to a stub.

One workable way to map it: one unit of the outline per module (week), titled as the module is, with its objectives as the unit's `topics` or in a module overview `document`, and each lesson's items listed in order, with a lesson's solutions and walk-throughs under the item they go with; types `video`, `reading`, `assignment` (practice ones with `assessment: {graded: false}`) and `survey` (Ungraded Plugin). What Coursera says of graded work goes in its `assessment`, never beside it: `graded`, `points`, `time_limit` (`HH:MM:SS`) and `attempts`. The week goes in each item's `when` (`week 2`), so `course outline` derives `week` from it. Every time estimate became `duration`, kept as `HH:MM:SS`. Each item's Coursera id went under `coursera: {item_id: ...}`, because every later lookup is by item id; nothing else of Coursera's bookkeeping is kept (its item type is the file's `type`, its lesson the item's place in the outline). A list with nothing in it, such as `references: []`, is left out. Item titles repeat ("Assignment Solutions" in every week), so give every item an explicit week-prefixed id, such as `w02-er-model-basics`, rather than letting the tool number repeats.

## Learner view: readings, lectures, files

Item pages are `/learn/<slug>/supplement/<itemId>/<name>` (reading), `/lecture/<itemId>/<name>` (video), `/assignment-submission/<itemId>/<name>` (graded: do not open). Week pages are `/learn/<slug>/home/module/<N>`; their links give every item's id, type and minutes.

Rather than open each page, call the same read-only endpoints the pages use, from inside any course page with `fetch(..., {credentials: 'include'})`. The course id appears in those calls, for example in `onDemandSupplements.v1/<courseId>~<itemId>`.

- **Reading:** `/api/onDemandSupplements.v1/<courseId>~<itemId>?includes=asset&fields=openCourseAssets.v1(typeName),openCourseAssets.v1(definition)`. The text is `definition.renderableHtmlWithMetadata.renderableHtml`. Pictures in it are pre-signed `imageAssetProxy` links. Attachments appear as links to `/api/rest/v1/asset/download/pdf/<assetId>`, which need the sign-in; resolve each with `/api/assets.v1/<assetId>?fields=fileExtension,url,name` to get a pre-signed link instead.
- **Lecture video and captions:** `/api/onDemandLectureVideos.v1/<courseId>~<itemId>?includes=video&fields=onDemandVideos.v1(sources,subtitlesVtt)`. `subtitlesVtt.en` is a signed caption link (other languages are there too). `sources` holds mp4 links by resolution (`/720p/index.mp4`, `/360p/...`), HLS and DASH playlists, and an audio-only mp3.
- **Lecture files (slides):** `/api/onDemandLectureAssets.v1/<courseId>~<itemId>/?includes=openCourseAssets` lists asset ids; resolve each with `assets.v1` as above.

Opening a reading does not mark it complete. Opening a lecture page autoplays the video and records progress, which is one more reason to use the endpoints.

## Staff view: graded items

- `/teach/<slug>/course/overview` lists the course's sessions. A session's `/teach/<slug>/<sessionId>/content` redirects to **Edit Content**, the editable outline, whose title and description fields are live. Item rows there have no link of their own.
- Each item row has a **View item** button. It opens a read view at `/teach/<slug>/<sessionId>/content/item/project/<itemId>`, with Edit as a separate button. Ask the user to open one item this way: what the page calls shows how to read the rest. Guessed addresses for item pages redirect elsewhere.
- The authoring branch id, `authoringBranch~...`, appears in that page's calls and in the export.

The read view loads, in order:

1. `/api/authoringCourseMaterials.v1/<authoringBranchId>?id=<authoringBranchId>&fields=material`: every item with its `atomId`, `name`, `timeCommitment` and `content.typeName` (`staffGraded`, `ungradedAssignment`, `ungradedWidget` and so on).
2. `/api/authoringAtoms.v2/<atomId>?id=<atomId>&fields=id,storedAtomVersion,status`: the version to read.
3. `/api/authoringAssignments.v1/<atomId>@<version>?id=<atomId>%40<version>&fields=id,name,introduction,reviewCriteria,graderInstructions,configuration,parts,assignmentLevelRubrics,passingFraction,timeCommitment`. Write the id raw in the path and encoded in `id=`; encoding the path's `@` gives 404. `parts` lists question groups (`questionGroupPartReference`) and written parts (`manualGradedQuestionPartReference`).
4. `/api/authoringAssignmentQuestionGroups.v1/<groupId>?id=...&fields=id,scoringWeight,questions`: a group's question ids and points per question.
5. `/api/authoringAssignmentMachineEvaluableQuestions.v1/<questionId>?id=...&fields=id,definition`: the question. `definition.typeName` is `mcq` (`correctOption`) or `checkbox` (`correctOptions`, `allowPartialScoring`). Each has `prompt` and `options` (each with `display`, `feedback` and `id`) as CML with `renderableHtml`.
6. `/api/authoringAssignmentManualGradedQuestions.v1/<partId>?id=...&fields=id,prompt,submissionSchema`: a written part. Asking for `definition` here returns only the id.

`authoringAssessments.v2` exists but refused every id tried. MPs and projects are usually instructions linking to outside documents, plus written parts. Ungraded Plugin items (`ungradedWidget`) are surveys in an outside tool: leave them as stubs.

A whole course's graded items can be several hundred requests. Run them in the page in one script that keeps going after the tool call times out, store results on `window`, and check back on progress.

## Getting data out of the browser pane

Text you read reaches the course only by passing through you or through a file. What worked, and what did not:

- **Pre-signed links** (`d3c33hcgiwev3.cloudfront.net/...?Expires=...&Signature=...`, `/api/subtitleAssetProxy.v1/...?expiry=...&hmac=...`): fetch them from the shell with `curl`, no sign-in. They expire within about a day, so collect and download in the same sitting.
- **Small results** (reading HTML, link lists): return them from the page script and write them to a scratch file.
- **Large results** (all graded items, about 1.5 MB): build a JSON blob in the page and offer it as a download (`<a download>` and `click()`). The user sees one save dialog, saves it to Downloads, and tells you. Downloads started by navigating straight to a file's address saved without a dialog.
- **Did not work:** posting to a local server (the page cannot reach it), the clipboard (the page has no focus), and links that open a new tab (the pane blocks new tabs not opened by the user).

## Files linked from the course

Coursera content often points elsewhere: Google Docs and Drive (solutions, MP instructions, walk-through videos, datasets), Zoom recordings, YouTube.

- A notice saying "log in to Google Docs @ <university>" does not mean the file is private. Test each link without signing in.
- A **Google Doc**: `https://docs.google.com/document/d/<id>/export?format=docx`. An **uploaded Office file** or a **Drive file**: `https://drive.usercontent.google.com/download?id=<id>&export=download&confirm=t`. The file name comes from the response's `Content-Disposition`. An HTML response titled "Google Drive: Sign-in" means the file is restricted.
- **Drive folders** always need a sign-in to list.
- Convert downloaded `.docx` and `.ipynb` with the tool's converter (`parse_file`, or `course convert`), and keep the original and its pictures beside it.

## Known problems

- **Question pools.** An exam's question group can hold several alternative questions, of which each learner gets one, worth the group's `scoringWeight` once. Write a group with more than one question as one question with variants, count its points once, and record the attempt settings from `configuration.attemptConfiguration` (`timeLimitForEachAttempt`, `attemptLimit`).
- **Maths in slide PDFs.** Office equations are drawn in a Cambria Math subset whose character map sends most letters to punctuation, and Symbol letters can arrive as Latin ones; the text cannot be recovered. The converter adds "Some symbols on this page could not be read from the PDF" to such pages; the PDF page is the only faithful copy.
- **What the converters now keep** (older imports may lack it; rebuild them): addresses written as plain text, underlining (key attributes, as `<u>`), superscripts and subscripts, multi-line `<code>` as code blocks, maths without markdown escapes, pictures that sat inside headings, Word bookmarks as links to their headings, and `<name>`-style placeholders in captions and slides.
- **Still lost:** spacing between words in slide text, the layout of slide tables, nested bullets, numbered steps in Word documents (each restarts at 1), and code in Word documents that is only styled as a monospaced font.
- **Into the course, not drafts:** imported items are the course as taught, so they are written as course files; what could not be read becomes a stub with `pending`.
