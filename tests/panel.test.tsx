import { expect, test } from 'claude-code/testing'

import { openCommand, openingsOf, partTitle, resolvePath, splitTitle } from '../hooks/course'

const OUTLINE = {
  ok: true,
  title: 'Databases',
  types: ['video', 'assignment', 'survey'],
  outline: {
    units: [
      { title: 'Week 1', items: [{ file: 'a.md', items: [{ file: 'b.md' }] }], topics: ['joins'] },
      { title: 'Week 2', items: [{ file: 'c.md' }, { file: 'a.md' }] },
    ],
  },
  unplaced: [],
  files: [
    { title: 'Joins', type: 'video', path: 'text/a.md', meta: { summary: 'About joins', original: '../../W1/a.pdf' } },
    { title: 'Joins: slides', type: 'slides', path: 'text/b.md', meta: {} },
    { title: 'Walk-through', type: 'reading', path: 'text/c.md', meta: { summary: 'A link to the video.', pending: 'the captions, from the video site: download them' } },
  ],
}
const STATUS = { ok: true, root: '/c/course-copilot', files_in: '/c', errors: 0, warnings: 2 }

const PANE = {
  plugin: 'course-copilot',
  component: 'Pane',
  requestId: 'course',
  props: {
    title: 'Course', isFocused: false, bodyColumns: 50, placement: 'dock',
    scroll: { offset: 0, bodyRows: 40 }, view: {},
  },
} as const

const world = (on: any, answers: { broken?: boolean; noViewer?: boolean; noUv?: boolean; isNarrow?: boolean } = {}) => {
  const seen = { shown: [] as string[], runs: [] as string[][], filled: [] as string[], opened: 0 }
  on('command.register', () => ({ value: { command: 'course-panel' } }))
  on('ui.open', () => { seen.opened++; return { value: answers.isNarrow ? { isPlaced: false, reason: 'narrow' } : { isPlaced: true } } })
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_: unknown, e: { cwd: string }) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/c/W1' }))
  on('session.machine', () => ({ value: { sysname: 'Darwin', release: '', machine: '', packageManagers: [], runtimes: [] } }))
  on('env.get', () => ({ value: '/home' }))
  on('fs.stat', (_: unknown, e: { path: string }) => {
    if (e.path.startsWith('C:') && e.path !== 'C:/c/course-copilot/course.yaml') throw new Error('ENOENT')
    if (e.path.startsWith('/c/W1/c') || e.path === '/c/course.yaml' || e.path.startsWith('/x')) throw new Error('ENOENT')
    return { value: { size: 1, isFile: true } }
  })
  on('mcp.call', (_: unknown, e: any) => {
    seen.shown.push(e.args.path)
    return { value: { content: [], isError: answers.noViewer === true } }
  })
  on('process.run', (_: unknown, e: { argv: string[] }) => {
    seen.runs.push([...e.argv])
    if (answers.noUv) throw new Error('ENOENT')
    const answer = answers.broken ? { ok: false, error: 'no course here' } : e.argv.includes('validate') ? { ok: false, errors: [], warnings: ['style.md: missing'] } : e.argv.includes('outline') ? OUTLINE : STATUS
    return { value: { exitCode: 0, stdout: JSON.stringify(answer), stderr: '' } }
  })
  on('prompt.read', () => ({ value: { text: '', cursor: 0 } }))
  on('prompt.fill', (_: unknown, e: { text: string }) => { seen.filled.push(e.text); return { isFilled: true } })
  on('tool.call', () => ({ result: {} }))
  return seen
}

test('it opens a week, a file and its part in place, on every surface', async ($, on) => {
  const seen = world(on)
  await $.command.run({ command: 'course-panel', args: '' } as any)
  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect(await ui.find({ type: 'Text', text: /^3 files$/ })).toBeDefined()
    await ui.press({ key: 'audit' })
    expect(seen.filled.at(-1)).toBe('Audit the whole course.')
    await ui.press({ key: 'check' })
    expect(await ui.find({ type: 'Text', text: /style.md: missing/ })).toBeDefined()
    await ui.press({ key: 'close-check' })
    expect(await ui.find({ key: 'fix' })).toBeUndefined()

    const menu = async (name: string) => (await ui.findAll({ type: 'Select' })).find((one: any) => one.key.startsWith(`${name}:`)) as any
    const labels = async (name: string) => (await menu(name)).props.options.map((one: any) => one.label)
    const pick = async (name: string, value: string) =>
      $.ui.select({ plugin: 'course-copilot', key: (await menu(name)).key, value, surface } as any)
    expect(await labels('add')).toEqual(['New', 'Week', 'Lecture', 'Assignment'])
    const before = (await menu('add')).key
    await pick('add', 'Week')
    expect(seen.filled.at(-1)).toBe('Add a new week to the course. It should cover: ')
    expect((await menu('add')).key).not.toBe(before)
    await pick('add', 'Assignment')
    expect(seen.filled.at(-1)).toBe('Add a new assignment to the course, in week ')

    await ui.press({ key: 'import' })
    expect(seen.filled.at(-1)).toBe('Import files into the course. Ask me whether to copy them (recommended) or link to their folder with a symlink. The files: ')
    expect(await menu('add-unit')).toBeUndefined()
    await ui.press({ key: 'unit:Week 1' })
    expect(await labels('add-unit')).toEqual(['New', 'Lecture', 'Assignment'])
    await pick('add-unit', 'Assignment')
    expect(seen.filled.at(-1)).toBe('Add a new assignment to "Week 1". It should cover: ')
    await ui.press({ key: 'import-unit' })
    expect(seen.filled.at(-1)).toBe('Import files into "Week 1". Ask me whether to copy them (recommended) or link to their folder with a symlink. The files: ')
    await ui.press({ key: 'compare' })
    expect(seen.filled.at(-1)).toBe('Find how other university courses teach what is in "Week 1", and compare.')
    expect(await ui.find({ key: 'unit:Week 2' })).toBeDefined()
    await ui.press({ key: 'audit-unit' })
    expect(seen.filled.at(-1)).toBe('Audit "Week 1" for gaps, ordering problems and objectives that are not covered.')

    await ui.press({ key: 'a.md' })
    expect(await ui.find({ type: 'Text', text: /About joins/ })).toBeDefined()
    expect(await ui.find({ key: 'unit:Week 2' })).toBeDefined()
    await ui.press({ key: 'open:a.md' })
    expect(seen.shown.at(-1)).toBe('/c/W1/a.pdf')
    await ui.press({ key: 'Open in its app:a.md' })
    expect(seen.runs.at(-1)).toEqual(['open', '/c/W1/a.pdf'])
    await ui.press({ key: 'a.md/b.md' })
    await ui.press({ key: 'open:a.md/b.md' })
    expect(seen.shown.at(-1)).toBe('/c/course-copilot/text/b.md')
    await ui.press({ key: 'a.md/b.md' })
    expect(await ui.find({ key: 'open:a.md/b.md' })).toBeUndefined()
    expect(await ui.find({ key: 'open:a.md' })).toBeDefined()
    await ui.press({ key: 'a.md' })
    expect(await ui.find({ key: 'open:a.md' })).toBeUndefined()
    await ui.press({ key: 'unit:Week 1' })
    expect(await ui.find({ key: 'a.md' })).toBeUndefined()

    await ui.press({ key: 'to-add' })
    await ui.press({ key: 'Week 2/c.md' })
    expect(await ui.find({ type: 'Text', text: /the captions/ })).toBeDefined()
    await ui.press({ key: 'add:Week 2/c.md' })
    expect(seen.filled.at(-1)).toContain('Walk-through')
    await ui.press({ key: 'back' })
    expect(await ui.find({ key: 'audit' })).toBeDefined()
    await ui.unmount()
  }
})

test('where the app cannot show a file, its program opens it', async ($, on) => {
  const seen = world(on, { noViewer: true })
  await $.command.run({ command: 'course-panel', args: '' } as any)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'unit:Week 1' })
  await ui.press({ key: 'a.md' })
  await ui.press({ key: 'Open text:a.md' })
  expect(seen.runs.at(-1)).toEqual(['open', '/c/course-copilot/text/a.md'])
  await ui.unmount()
})

// Closing by hand leads here too, through `ui.close`, which this kit cannot raise.
test('while it is not on screen, it offers itself above the prompt', async ($, on) => {
  const answers = { isNarrow: true }
  const seen = world(on, answers)
  on('ui.render', (engine: any, e: any) => {
    const { Text } = engine.ui.resolve(e)
    return <Text>engine</Text>
  })
  for (const surface of ['terminal', 'desktop'] as const) {
    answers.isNarrow = true
    await $.command.run({ command: 'course-panel', args: '' } as any)
    const band = await $.ui.mount({
      plugin: 'course-copilot', component: 'AbovePrompt', requestId: 'band', surface,
      props: { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 10, bodyColumns: 80, scroll: { offset: 0, bodyRows: 9 }, view: {} },
    } as any)
    expect(await band.find({ key: 'course-actions' })).toBeDefined()
    answers.isNarrow = false
    const before = seen.opened
    await band.press({ key: 'course-actions' })
    expect(seen.opened).toBe(before + 1)
    expect(await band.find({ key: 'course-actions' })).toBeUndefined()
    await band.unmount()
  }
})

test('a request names the folder of a course opened from elsewhere', async ($, on) => {
  const seen = world(on)
  await $.command.run({ command: 'course-panel', args: '/c' } as any)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'audit' })
  expect(seen.filled.at(-1)).toBe('Audit the whole course in /c.')
  await ui.press({ key: 'unit:Week 1' })
  await ui.press({ key: 'a.md' })
  await ui.press({ key: 'ask:a.md' })
  expect(seen.filled.at(-1)).toBe('About "Joins" (a.md) of the course in /c: ')
  await ui.unmount()
})

test('a course.yaml that is not a Course Copilot course opens nothing', async ($, on) => {
  const seen = world(on, { broken: true })
  on('ui.render', (engine: any, e: any) => {
    const { Text } = engine.ui.resolve(e)
    return <Text>engine</Text>
  })
  await $.session.start({ cwd: '/c/W1', surface: 'desktop', isInteractive: true })
  for (let i = 0; i < 50 && seen.runs.length < 2; i++) await Promise.resolve()
  const band = await $.ui.mount({
    plugin: 'course-copilot', component: 'AbovePrompt', requestId: 'band', surface: 'desktop',
    props: { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 10, bodyColumns: 80, scroll: { offset: 0, bodyRows: 9 }, view: {} },
  } as any)
  expect(seen.runs.length).toBe(2)
  expect(seen.opened).toBe(0)
  expect(await band.find({ key: 'course-actions' })).toBeUndefined()
  await band.unmount()
})

test('a course is found from a folder of it on Windows, and read without a shell', async ($, on) => {
  const seen = world(on)
  await $.session.start({ cwd: 'C:\\c\\W1', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(seen.opened).toBe(1)
  expect(seen.runs.map(run => run[0])).toEqual(['uv', 'uv'])
  await ui.unmount()
})

test('without uv, it says what to install', async ($, on) => {
  world(on, { noUv: true })
  const { text } = await $.command.run({ command: 'course-panel', args: '' } as any) as any
  expect(text).toMatch(/Install it from https:\/\/docs\.astral\.sh\/uv/)
})

test('in a course, the panel opens by itself', async ($, on) => {
  const seen = world(on)
  await $.session.start({ cwd: '/c/W1', surface: 'desktop', isInteractive: true })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(seen.opened).toBe(1)
  // The count is colored, and so is the title of what it counts; the units stay plain.
  const colored = async () => (await ui.findAll({ type: 'Text' })).filter((one: any) => one.props.color === 'warning').length
  expect(await colored()).toBe(1)
  await ui.press({ key: 'unit:Week 2' })
  expect(await colored()).toBe(2)
  await ui.press({ key: 'c.md' })
  expect(await ui.find({ type: 'Text', text: /^A link to the video\.$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Not in your course yet: the captions$/ })).toBeDefined()
  await ui.unmount()
})

test('outside a course it stays closed, and says why when asked', async ($, on) => {
  const seen = world(on, { broken: true })
  await $.session.start({ cwd: '/x/y', surface: 'desktop', isInteractive: true })
  expect(seen.opened).toBe(0)
  const ran = await $.command.run({ command: 'course-panel', args: '"/x/y"' } as any)
  expect(ran.text).toBe('no course here')
  expect(seen.runs.at(-1)?.at(-1)).toBe('/x/y')
})

test('paths resolve, and only documents are opened', async () => {
  expect(resolvePath('/c/course-copilot/text', '../../W 1/a.pdf')).toBe('/c/W 1/a.pdf')
  expect(openCommand('Darwin', '/c/run.command')).toEqual(['open', '-R', '/c/run.command'])
  expect(openCommand('Linux', '/c/run.sh')).toEqual(['xdg-open', '/c'])
})

test('titles are shortened, and the useful way to open a file comes first', async () => {
  expect(splitTitle('Week 2. Keys')).toEqual({ number: '2', name: 'Keys' })
  expect(splitTitle('Course-wide')).toEqual({ number: '', name: 'Course-wide' })
  expect(partTitle('Keys: slides', 'Keys')).toBe('Slides')
  expect(partTitle('Assignment 1 solutions', 'Assignment 1')).toBe('Assignment 1 solutions')
  const file = { file: '', title: '', type: '', summary: '', pending: '', recording: '', original: '', text: '/t.md', parts: [] }
  const labels = (change: object) => openingsOf({ ...file, ...change }).map(way => `${way.label} ${way.path}`)
  expect(labels({ recording: '/a.mp4', original: '/a.vtt' })).toEqual(['Watch /a.mp4', 'Open text /t.md'])
  expect(labels({ original: '/a.json' })).toEqual(['Open /t.md'])
  expect(labels({ original: '/a.docx' })).toEqual(['Open /a.docx', 'Open text /t.md'])
})
