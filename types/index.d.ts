export type CourseFile = {
  file: string
  title: string
  type: string
  summary: string
  /** What is needed to bring the material in, on a file that stands for it. */
  pending: string
  /** The instructor's own file, absolute; empty when there is none. */
  original: string
  /** The video of a lecture, absolute; empty when there is none. */
  recording: string
  /** The course's text of it, absolute. */
  text: string
  /** What goes with it: a lecture's slides, an assignment's solutions. */
  parts: CourseFile[]
}

export type CourseUnit = { title: string; topics: string[]; files: CourseFile[] }

export type Course = {
  title: string
  home: string
  errors: number
  warnings: number
  /** The kinds of file the course declares. */
  types: string[]
  units: CourseUnit[]
}

/** What `course validate` found; both empty when the course is sound. */
export type CourseCheck = { errors: string[]; warnings: string[] }

export type PanelView = {
  /** The folder asked for with /course-panel; empty for the session's own. */
  path: string
  /** Whether the panel is on screen, so that it can offer itself when it is not. */
  isShown: boolean
  isLoading: boolean
  problem: string
  /** The course's units, or only the files whose material is still to add. */
  list: 'course' | 'to-add'
  /** The open unit, by title. */
  unit: string
  /** The rows open in the list: a file, then the part of it that is open, and so on down. */
  trail: string[]
  /** How many times something was picked from a New menu. */
  added: number
  isChecking: boolean
  check: CourseCheck | null
}

declare module 'claude-code' {
  interface PluginState {
    'course-copilot': { course: Shaped<Course | null>; view: Shaped<PanelView> }
  }
}
