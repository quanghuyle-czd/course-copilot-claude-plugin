import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Course, CourseCheck, CourseFile, CourseUnit, PanelView } from '../types'
import {
  addable, gapsOf, groupsOf, missingPart, openCommand, openingsOf, partTitle, splitTitle, toCourse, totals, unitWord,
} from './course'

const PANE = 'course'
const COMMAND = 'course-panel'
// The color of what is still to add: its title in the list, and the count that says what the color means.
const MISSING = 'warning'

// The first line of a New menu, which is its name and not a choice.
const ADD = 'add'

// Course Copilot copies a file from outside the course's folder, and follows one it can reach through a symlink there.
const addFilesTo = (place: string) =>
  `Add files to ${place}. Ask me whether to copy them (recommended) or link to their folder with a symlink. The files: `

const START: PanelView = {
  path: '', isShown: false, isLoading: false, problem: '', list: 'course', unit: '', trail: [], added: 0, isChecking: false, check: null,
}
/** How many problems of a check are listed; the rest are counted. */
const LISTED = 12

// Change a tag when its value's fields change.
const course = atom({ plugin: 'course-copilot', key: 'course' } as const, null, { shape: 'course-4' })
const view = atom({ plugin: 'course-copilot', key: 'view' } as const, START, { shape: 'view-8' })

let loads = 0
let isStale = false

/** A path as the course command prints it, with `/` on Windows too. */
const slashed = (path: string) => (/^[A-Za-z]:\\|^\\\\/.test(path) ? path.replaceAll('\\', '/') : path)

const exists = async ($: EngineInterface, path: string) => {
  try {
    await $.fs.stat(path)
    return true
  } catch {
    return false
  }
}

const isCourse = async ($: EngineInterface, folder: string) => {
  for (let dir = slashed(folder); dir !== ''; dir = dir.slice(0, Math.max(0, dir.lastIndexOf('/')))) {
    if (await exists($, `${dir}/course.yaml`)) return true
    if (await exists($, `${dir}/course-copilot/course.yaml`)) return true
  }
  return false
}

/** Runs the `course` command as `bin/course` does, but without a shell, which a bare Windows may lack. */
const ask = async ($: EngineInterface, path: string, args: string[]) => {
  const command = ['uv', 'run', '--quiet', '--project', $.plugin.root, 'course', ...args, '--path', path]
  const ran = await $.process.run(command, { timeoutMs: 60_000 }).catch(() => {
    throw new Error('Course Copilot could not run uv. Install it from https://docs.astral.sh/uv/ and open a new session.')
  })
  let answer
  try {
    answer = JSON.parse(ran.stdout)
  } catch {
    throw new Error(ran.stderr.trim().split('\n').pop() || 'The course could not be read.')
  }
  // A check that finds problems is not `ok` either, but says what it found.
  if (!answer.ok && !answer.errors) throw new Error(answer.error ?? 'The course could not be read.')
  return answer
}

const load = async ($: EngineInterface) => {
  const mine = ++loads
  isStale = false
  await update($, view, now => ({ ...now, isLoading: true }))
  let found: Course | null = null
  let problem = ''
  try {
    const path = (await read($, view)).path || (await $.session.cwd())
    const [outline, status] = await Promise.all([
      ask($, path, ['outline', '--meta']),
      ask($, path, ['status']),
    ])
    found = toCourse(outline, status)
  } catch (error) {
    problem = error instanceof Error ? error.message : String(error)
  }
  if (mine !== loads) return
  // A failed read keeps the last good outline on screen, under the reason.
  if (found) await update($, course, () => found)
  await update($, view, now => ({ ...now, isLoading: false, problem }))
}

const runCheck = async ($: EngineInterface) => {
  await update($, view, now => ({ ...now, isChecking: true, check: null }))
  let check: CourseCheck | null = null
  try {
    const path = (await read($, view)).path || (await $.session.cwd())
    const { errors, warnings } = await ask($, path, ['validate', '--strict'])
    check = { errors, warnings }
    // The person may have changed files in their own programs, which nothing here hears about.
    await load($)
  } catch (error) {
    $.ui.toast(`Could not check the course: ${error instanceof Error ? error.message : error}`)
  }
  await update($, view, now => ({ ...now, isChecking: false, check }))
}

const show = async ($: EngineInterface) => {
  const { isPlaced } = await $.ui.open({ id: PANE, title: 'Course' })
  await update($, view, now => ({ ...now, isShown: isPlaced }))
}

const openInProgram = async ($: EngineInterface, path: string) => {
  try {
    if (!(await exists($, path))) throw new Error('missing')
    const { sysname } = await $.session.machine()
    const ran = await $.process.run(openCommand(sysname, path))
    // Explorer answers 1 even when it opened the file.
    if (ran.exitCode !== 0 && sysname !== 'Windows_NT') throw new Error('failed')
  } catch {
    $.ui.toast(`Could not open ${path.split('/').pop()}`)
  }
}

/** Opens the file beside the chat, in the desktop app's own viewer; where there is none, in its program. */
const openInClaude = async ($: EngineInterface, path: string) => {
  try {
    if (!(await exists($, path))) throw new Error('missing')
    const shown = await $.mcp.call('ccd_view', 'show_pane', { pane: 'file', path })
    if (!shown.isError) return
  } catch {
    // A terminal session has no viewer, and the app shows only files of the session's own folders.
  }
  await openInProgram($, path)
}

/** Puts a request in the prompt box for the person to finish and send, after anything they typed. */
const draft = async ($: EngineInterface, text: string) => {
  const box = await $.prompt.read()
  const filled = await $.prompt.fill({ text: box.text.trim() ? `\n${text}` : text, mode: 'append' })
  if (!filled.isFilled) $.ui.toast('The prompt box is not available right now.')
}

const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: COMMAND,
      description: 'Show the course beside the chat',
      argumentHint: '[course folder]',
    })
    const started = await next(e)
    void (async () => {
      const { path } = await read($, view)
      if (path === '' && !(await isCourse($, e.cwd))) return
      await load($)
      // A `course.yaml` that Course Copilot cannot read is some other tool's: leave that folder alone.
      if (await read($, course)) await show($)
    })().catch(error => $.ui.log(`course-panel: ${error}`, { to: 'debug' }))
    return started
  })

  on('command.run', { command: COMMAND }, async ($, e) => {
    const typed = e.args.trim().replace(/^(['"])(.*)\1$/, '$2')
    const home = (await $.env.get('HOME')) ?? (await $.env.get('USERPROFILE')) ?? ''
    const path = typed.replace(/^~(?=\/|$)/, home)
    const before = await read($, view)
    if (path !== before.path) {
      await update($, course, () => null)
      await update($, view, () => ({ ...START, path }))
    }
    await show($)
    await load($)
    const { problem } = await read($, view)
    return { text: problem || 'Course panel opened.' }
  })

  on('ui.close', { id: PANE }, async ($, e, next) => {
    const closed = await next(e)
    await update($, view, now => ({ ...now, isShown: false }))
    return closed
  })

  // With the panel closed, a way back to it above the prompt.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const { isShown } = await read($, view)
    if (isShown || e.props.hasSurvey || !(await read($, course))) return next(e)
    const { Box, Button } = $.ui.resolve(e)
    return (
      <Box>
        <Button
          key="course-actions"
          onPress={async () => {
            await show($)
            await load($)
          }}
        >
          Course Panel
        </Button>
      </Box>
    )
  })

  // Claude may have changed the course: read it again once the turn is over.
  on('tool.call', async ($, e, next) => {
    const ran = await next(e)
    if (['Edit', 'Write', 'Bash', 'PowerShell'].includes(e.tool)) isStale = true
    return ran
  })

  on('turn.complete', async ($, e, next) => {
    const done = await next(e)
    if (isStale && (await read($, course))) void load($).catch(() => undefined)
    return done
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button, Select } = $.ui.resolve(e)
    const found = await read($, course)
    const now = await read($, view)
    const set = (change: Partial<PanelView>) => update($, view, old => ({ ...old, ...change }))

    if (!found) {
      return (
        <Box flexDirection="column" gap={1}>
          <Text dimColor={!now.problem}>{now.isLoading ? 'Reading the course…' : now.problem || 'No course here.'}</Text>
          {!now.isLoading && <Text dimColor>Open one with /{COMMAND} and its folder.</Text>}
        </Box>
      )
    }

    // Requests name the course's folder only when it is not the one the session is in.
    const elsewhere = now.path ? ` of the course in ${found.home}` : ''
    const theCourse = now.path ? `the course in ${found.home}` : 'the course'

    // Room between the rows of a list. A terminal has only whole lines to give, which is too much.
    const roomy = e.surface === 'terminal' ? 0 : 1
    const snug = e.surface === 'terminal' ? 0 : 0.5
    // An app draws a plain Button's label a little in from its edge; text beside one starts there too.
    const inset = e.surface === 'terminal' ? 0 : 0.7

    // Between the header and the list: more than between two rows, so each reads as a group.
    const apart = e.surface === 'terminal' ? 1 : 2
    // The column of unit numbers: two digits and a little air.
    const numbers = e.surface === 'terminal' ? 3 : 2

    const heading = (text: string) => (
      <Box paddingLeft={inset}><Text size="footnote" weight="semibold" dimColor>{text}</Text></Box>
    )

    /** A menu of what can be made new in the course, or in one of its units; a choice starts the request in the prompt box. */
    const addMenu = (one?: CourseUnit) => {
      const word = unitWord(found.units)
      const place = one ? `"${one.title}"${elsewhere}` : theCourse
      const choices = [
        ...(one ? [] : [{ label: word[0]?.toUpperCase() + word.slice(1), text: `Add a new ${word} to ${place}. It should cover: ` }]),
        ...addable(found.types).map(label => {
          const kind = label.toLowerCase()
          const thing = kind === 'slides' ? 'new slides' : `a new ${kind}`
          return { label, text: `Add ${thing} to ${place}${one ? '. It should cover: ' : `, in ${word} `}` }
        }),
      ]
      // A menu keeps showing what was picked; a new key each time puts it back to its first line.
      return (
        <Select
          key={`${one ? 'add-unit' : 'add'}:${now.added}`}
          value={ADD}
          options={[{ value: ADD, label: 'New' }, ...choices.map(({ label }) => ({ value: label, label }))]}
          onSelect={async picked => {
            const choice = choices.find(({ label }) => label === picked)
            if (!choice) return
            await draft($, choice.text)
            await set({ added: now.added + 1 })
          }}
        />
      )
    }

    /** What can be done with an open unit, on its own line in the list. */
    const unitActions = (one: CourseUnit) => {
      const name = `"${one.title}"${elsewhere}`
      const links = [
        { key: 'audit-unit', label: 'Audit', text: `Audit ${name} for gaps, ordering problems and objectives that are not covered.` },
        { key: 'compare', label: 'Compare', text: `Find how other university courses teach what is in ${name}, and compare.` },
        { key: 'add-files-unit', label: 'Add files', text: addFilesTo(name) },
      ]
      return (
        <Box gap={1} alignItems="center">
          {links.map(link => (
            <Button key={link.key} plain dimColor onPress={() => draft($, link.text)}>{link.label}</Button>
          ))}
          {addMenu(one)}
        </Box>
      )
    }

    /** One line of a list, which a press opens in place or closes. What is still to add has its title in MISSING. */
    const row = (key: string, title: string, isOpen: boolean, change: Partial<PanelView>, isMissing = false, number?: string, tools?: JSX.Element) => (
      <Box key={`row:${key}`} justifyContent="space-between" gap={2} {...(tools ? { flexWrap: 'wrap', rowGap: snug, alignItems: 'center' } : {})}>
        <Box flexShrink={1} marginLeft={number === '' ? -inset : 0}>
          {number && <Box width={numbers} flexShrink={0}><Text dimColor tabular>{number}</Text></Box>}
          <Button key={key} plain label={title} onPress={() => set(change)}>
            {isOpen || isMissing
              ? <Text weight={isOpen ? 'semibold' : undefined} color={isMissing ? MISSING : undefined}>{title}</Text>
              : title}
          </Button>
        </Box>
        {tools && <Box flexShrink={0}>{tools}</Box>}
      </Box>
    )

    const unit = found.units.find(one => one.title === now.unit)

    /** A file's line and, open, what it is about, the ways to open it and what goes with it. */
    const fileRow = (file: CourseFile, title: string, key: string, depth: number) => {
      const isOpen = now.trail[depth] === key
      const above = now.trail.slice(0, depth)
      return (
        <Box flexDirection="column" gap={snug}>
          {row(key, `${isOpen ? '▾' : '▸'} ${title}`, isOpen, { trail: isOpen ? above : [...above, key] },
            now.list !== 'to-add' && file.pending !== '')}
          {isOpen && fileBody(file, key, depth)}
        </Box>
      )
    }

    const fileBody = (file: CourseFile, key: string, depth: number): JSX.Element => {
      const [first, ...others] = openingsOf(file)
      const open = (way: NonNullable<typeof first>) =>
        way.how === 'claude' ? openInClaude($, way.path) : openInProgram($, way.path)
      return (
        <Box
          flexDirection="column"
          gap={1}
          paddingX={1}
          paddingY={snug}
          marginLeft={depth === 0 ? inset : 1}
          marginBottom={snug}
          {...(depth === 0 ? { borderStyle: 'round', borderColor: 'promptBorder' } : {})}
        >
          {(file.summary || file.pending) && (
            <Box flexDirection="column" gap={snug}>
              {file.summary && <Text>{file.summary}</Text>}
              {file.pending && <Text color={MISSING}>Not in your course yet: {missingPart(file.pending)}</Text>}
            </Box>
          )}
          {file.pending ? (
            <Box>
              <Button
                key={`add:${key}`}
                onPress={() => draft($, `Help me add the material for "${file.title}" (${file.file})${elsewhere}.`)}
              >
                Add it
              </Button>
            </Box>
          ) : (
            <Box gap={1} flexWrap="wrap" alignItems="center">
              {first && <Button key={`open:${key}`} onPress={() => open(first)}>{first.label}</Button>}
              <Button key={`ask:${key}`} onPress={() => draft($, `About "${file.title}" (${file.file})${elsewhere}: `)}>
                Ask Claude
              </Button>
              {others.map(way => (
                <Button key={`${way.label}:${key}`} plain dimColor onPress={() => open(way)}>{way.label}</Button>
              ))}
            </Box>
          )}
          {file.parts.length > 0 && (
            <Box flexDirection="column" gap={snug} marginLeft={-inset}>
              {heading('Goes with this')}
              {file.parts.map(part => fileRow(part, partTitle(part.title, file.title), `${key}/${part.file}`, depth + 1))}
            </Box>
          )}
        </Box>
      )
    }

    /** A week opened in the list: its topics, and its files by what they are for. */
    const unitBody = (one: CourseUnit) => {
      const groups = groupsOf(one.files)
      return (
        <Box flexDirection="column" gap={1} paddingLeft={splitTitle(one.title).number ? numbers : 0} paddingBottom={1}>
          {one.topics.length > 0 && <Box paddingLeft={inset}><Text dimColor>{one.topics.join(' · ')}</Text></Box>}
          {groups.map(group => (
            <Box flexDirection="column" gap={snug}>
              {groups.length > 1 && heading(group.name)}
              {group.files.map(file => fileRow(file, file.title, file.file, 0))}
            </Box>
          ))}
        </Box>
      )
    }

    const { files, toAdd } = totals(found.units)

    if (now.list === 'to-add') {
      return (
        <Box flexDirection="column" gap={1}>
          <Box>
            <Button key="back" plain dimColor onPress={() => set({ list: 'course', trail: [] })}>‹ Course</Button>
          </Box>
          <Box flexDirection="column">
            <Text weight="semibold">{toAdd} to add</Text>
            <Text dimColor>Material your course mentions that isn't here yet.</Text>
          </Box>
          {found.units.filter(one => gapsOf(one).length > 0).map(one => (
            <Box flexDirection="column" gap={snug}>
              {heading(one.title)}
              {gapsOf(one).map(gap => fileRow(gap, gap.title, `${one.title}/${gap.file}`, 0))}
            </Box>
          ))}
        </Box>
      )
    }

    const checkResult = ({ errors, warnings }: CourseCheck) => {
      const problems = [...errors, ...warnings]
      return (
        <Box flexDirection="column">
          {problems.length === 0 && <Text color="success">No errors or warnings found.</Text>}
          {problems.slice(0, LISTED).map((problem, at) => (
            <Text color={at < errors.length ? 'error' : 'warning'}>{problem}</Text>
          ))}
          {problems.length > LISTED && <Text dimColor>and {problems.length - LISTED} more</Text>}
          <Box gap={2}>
            {problems.length > 0 && (
              <Button
                key="fix"
                plain
                onPress={() => draft($, `Run \`course validate --strict\` on ${theCourse} and fix what it finds.`)}
              >
                Ask Claude to fix
              </Button>
            )}
            <Button key="close-check" plain dimColor onPress={() => set({ check: null })}>Close</Button>
          </Box>
        </Box>
      )
    }

    return (
      <Box flexDirection="column" gap={apart}>
        <Box flexDirection="column" gap={1}>
          <Box flexDirection="column" gap={snug / 2}>
            <Text weight="semibold">{found.title}</Text>
            <Box gap={1}>
              <Text dimColor>{count(files, 'file')}</Text>
              {toAdd > 0 && (
                <Button key="to-add" plain onPress={() => set({ list: 'to-add', unit: '', trail: [] })}>
                  <Text color={MISSING}>{`${toAdd} to add ›`}</Text>
                </Button>
              )}
            </Box>
          </Box>
          <Box gap={1} flexWrap="wrap" alignItems="center">
            <Button
              key="audit"
              onPress={() => draft($, now.path ? `Audit the whole course in ${found.home}.` : 'Audit the whole course.')}
            >
              Audit all
            </Button>
            <Button key="check" onPress={() => runCheck($)}>{now.isChecking ? 'Checking…' : 'Check files'}</Button>
            {addMenu()}
            <Button key="add-files" onPress={() => draft($, addFilesTo(theCourse))}>Add files</Button>
          </Box>
          {now.problem && <Text color="error">Could not read the course again: {now.problem}</Text>}
          {now.check && checkResult(now.check)}
        </Box>
        <Box flexDirection="column" gap={roomy}>
          {found.units.map(one => {
            const { number, name } = splitTitle(one.title)
            const isOpen = one === unit
            return (
              <Box flexDirection="column" gap={1}>
                {row(`unit:${one.title}`, name, isOpen, { unit: isOpen ? '' : one.title, trail: [] }, false, number, isOpen ? unitActions(one) : undefined)}
                {isOpen && unitBody(one)}
              </Box>
            )
          })}
        </Box>
      </Box>
    )
  })
}
