import type { Course, CourseFile, CourseUnit } from '../types'

type Item = { file: string; items?: Item[] }
type Meta = { summary?: string; pending?: unknown; original?: string; recording?: string }
type Outline = {
  title: string
  types?: string[]
  outline: { units: { title: string; topics?: string[]; items?: Item[] }[] }
  unplaced?: string[]
  files: { title: string; type: string | null; path: string; meta?: Meta }[]
}
type Status = { root: string; files_in: string; errors: number; warnings: number }

/** `path` from the folder `from`, with its `..` steps taken. */
export const resolvePath = (from: string, path: string): string => {
  if (/^(\/|[A-Za-z]:[\\/])/.test(path)) return path
  const parts = from.split('/')
  for (const step of path.split('/')) {
    if (step === '..') parts.pop()
    else if (step !== '.' && step !== '') parts.push(step)
  }
  return parts.join('/')
}

/** The course as the panel draws it, from `course outline --meta` and `course status`. */
export const toCourse = (outline: Outline, status: Status): Course => {
  const byName = new Map(outline.files.map(file => [file.path.split('/').pop() ?? '', file]))
  const textDir = `${status.root}/text`

  const toFiles = (items: Item[]): CourseFile[] =>
    items.map(item => {
      const known = byName.get(item.file)
      const meta = known?.meta ?? {}
      return {
        file: item.file,
        title: known?.title ?? item.file,
        type: known?.type ?? '',
        summary: meta.summary ?? '',
        pending: meta.pending ? String(meta.pending) : '',
        original: meta.original ? resolvePath(textDir, meta.original) : '',
        recording: meta.recording ? resolvePath(textDir, meta.recording) : '',
        text: known ? `${status.root}/${known.path}` : `${textDir}/${item.file}`,
        parts: toFiles(item.items ?? []),
      }
    })

  const units: CourseUnit[] = outline.outline.units.map(unit => ({
    title: unit.title,
    topics: unit.topics ?? [],
    files: toFiles(unit.items ?? []),
  }))
  const unplaced = outline.unplaced ?? []
  if (unplaced.length > 0) {
    units.push({ title: 'Not placed yet', topics: [], files: toFiles(unplaced.map(file => ({ file }))) })
  }
  return { title: outline.title, home: status.files_in, errors: status.errors, warnings: status.warnings, types: outline.types ?? [], units }
}

/** The files and everything under them, in order. */
export const allOf = (files: CourseFile[]): CourseFile[] => files.flatMap(file => [file, ...allOf(file.parts)])

/** What a file still needs, in a few words: `pending` up to where it goes on to say how to get it. */
export const missingPart = (pending: string): string => pending.split(/\s*[,;:(]/)[0] || pending

export const gapsOf = (unit: CourseUnit): CourseFile[] => allOf(unit.files).filter(file => file.pending !== '')

/** How many files the units hold, one that is in several counted once. */
export const totals = (units: CourseUnit[]) => {
  const files = new Map(units.flatMap(unit => allOf(unit.files)).map(file => [file.file, file]))
  return { files: files.size, toAdd: [...files.values()].filter(file => file.pending !== '').length }
}

const GROUPS: [string, string[]][] = [
  ['Lectures', ['video', 'lecture', 'lesson', 'session', 'slides']],
  ['Assignments', ['assignment', 'exercise', 'lab', 'homework', 'project', 'quiz']],
  ['Exams', ['exam']],
]

/** A unit's files by what they are for, in the unit's order; a group with none is left out. */
export const groupsOf = (files: CourseFile[]): { name: string; files: CourseFile[] }[] => {
  const nameOf = (file: CourseFile) => GROUPS.find(([, types]) => types.includes(file.type))?.[0] ?? 'Other'
  return [...GROUPS.map(([name]) => name), 'Other']
    .map(name => ({ name, files: files.filter(file => nameOf(file) === name) }))
    .filter(group => group.files.length > 0)
}

/** "Week 2. Keys" as its number and name, for a list where every row would say "Week". */
export const splitTitle = (title: string): { number: string; name: string } => {
  const found = /^(?:Week|Unit|Module|Part|Session|Lecture)\s+(\d+)\s*[.:]\s*(\S.*)$/i.exec(title)
  return { number: found?.[1] ?? '', name: found?.[2] ?? title }
}

/** What the course calls its units, from their titles: "week", "module"; "unit" when they do not say. */
export const unitWord = (units: CourseUnit[]): string =>
  units.map(unit => /^(week|unit|module|part|session|lecture)\s+\d+/i.exec(unit.title)?.[1]?.toLowerCase()).find(Boolean) ?? 'unit'

const ADDABLE: [string, string][] = [
  ['video', 'Lecture'], ['lecture', 'Lecture'], ['lesson', 'Lesson'], ['session', 'Session'], ['slides', 'Slides'],
  ['reading', 'Reading'], ['assignment', 'Assignment'], ['exercise', 'Exercise'], ['lab', 'Lab'], ['quiz', 'Quiz'],
  ['project', 'Project'], ['exam', 'Exam'],
]

/** The kinds of material that can be added, of those the course uses. */
export const addable = (types: string[]): string[] => [
  ...new Set(ADDABLE.filter(([type]) => types.includes(type)).map(([, label]) => label)),
]

/** A part's title without the title it is listed under: "Keys: slides" under "Keys" is "Slides". */
export const partTitle = (part: string, whole: string): string => {
  const rest = part.startsWith(`${whole}: `) ? part.slice(whole.length + 2) : ''
  return rest ? rest[0]?.toUpperCase() + rest.slice(1) : part
}

// Opened in their own program. Anything else is only shown in its folder, since opening it could run it.
const DOCUMENTS = /\.(pdf|docx?|pptx?|xlsx?|odt|odp|ods|key|pages|numbers|md|txt|csv|rtf|png|jpe?g|gif|mp4|mov|vtt|srt)$/i

// What the desktop app's file viewer is asked to show. Office files, audio and video go to their own program.
export const isViewable = (path: string): boolean => /\.(pdf|md|txt|csv|json|ipynb|ya?ml|html?|vtt|srt|png|jpe?g|gif|webp|svg|py|sql|java|js|ts|c|cpp|h)$/i.test(path)

export type Opening = { label: string; path: string; how: 'claude' | 'program' }

// What a course site exports: kept as the source of the text, which is the one to read.
const RAW = /\.(json|vtt|srt)$/i

/** The ways to open a file, the most useful first. */
export const openingsOf = (file: CourseFile): Opening[] => {
  const { recording, original, text } = file
  const openings: Opening[] = []
  if (recording) openings.push({ label: 'Watch', path: recording, how: 'program' })
  if (original && !RAW.test(original)) {
    openings.push({ label: 'Open', path: original, how: isViewable(original) ? 'claude' : 'program' })
    if (isViewable(original)) openings.push({ label: 'Open in its app', path: original, how: 'program' })
  }
  openings.push({ label: openings.length > 0 ? 'Open text' : 'Open', path: text, how: 'claude' })
  return openings
}

export const openCommand = (sysname: string, path: string): string[] => {
  const isDocument = DOCUMENTS.test(path)
  const folder = path.slice(0, path.lastIndexOf('/'))
  if (sysname === 'Darwin') return isDocument ? ['open', path] : ['open', '-R', path]
  if (sysname === 'Windows_NT') return ['explorer.exe', (isDocument ? path : folder).replaceAll('/', '\\')]
  return ['xdg-open', isDocument ? path : folder]
}
