import { expect, test, type Locator, type Page, type Route } from '@playwright/test';
import type { components } from '../src/api/schema';
import { workflowDraftOf, workflowVersionOf } from './settings';

type Schemas = components['schemas'];
type Values = Record<string, unknown>;

/**
 * The workflow editor in a real browser against the dev server with the API
 * stubbed: React Flow draws the graph at its actual size, at the places the
 * page works out; a wire drawn by dragging from one handle to another edits
 * the draft, a port that doesn't take the wire's type is greyed out while it
 * is dragged, and the check after the drop marks the rest; a step
 * added from the toolbar opens in the drawer, clear of the box it shows.
 * jsdom has no layout, so this is where the drags and the scrolling are
 * tried.
 */

/** Where the browser keeps whether the graph draws its inputs: `INPUTS_SHOWN_KEY`. */
const INPUTS_SHOWN_KEY = 'unicon.workflow-graph.inputs';

const CLASSIC = `# kenny/tuned, a workflow.
inputs:
  submission: {type: file, title: Solution}
  language: {type: enum, options: [c, cpp, java, kotlin, python, javascript, typescript, csharp, rust, r, ruby], title: Language}
  time_limit: {type: number, title: Time limit}
  memory_limit: {type: number, title: Memory limit}
  input: {type: file, title: Input}
  answer: {type: file, title: Answer}
  checker: {type: folder, title: Checker}
steps:
  - id: build
    use: unicon/exec
    with:
      program: ["\${{ inputs.submission }}"]
      language: \${{ inputs.language }}
  - id: run
    use: unicon/exec
    with:
      program: ["\${{ inputs.submission }}"]
      language: \${{ inputs.language }}
      data:
        input: \${{ inputs.input }}
      cpu_time_limit: \${{ inputs.time_limit }}
      memory_limit: \${{ inputs.memory_limit }}
  - id: check
    use: unicon/exec
    with:
      program: ["\${{ inputs.checker }}"]
      language: python
      entry: check.py
      data:
        output: \${{ steps.run.output }}
        answer: \${{ inputs.answer }}
      cpu_time_limit: 1
      memory_limit: 64
outputs:
  log: \${{ steps.build.log }}
`;

/** The types the server says a wire into a port of `type` may carry. */
const accepts = (type: string): string[] =>
  type === 'text'
    ? ['text', 'number', 'boolean', 'enum']
    : type === 'folder'
      ? ['file', 'folder']
      : type === 'named_files'
        ? []
        : [type];

const port = (
  type: Schemas['PrimitivePort']['type'],
  more: Partial<Schemas['PrimitivePort']> = {},
): Schemas['PrimitivePort'] => ({
  type,
  accepts: accepts(type),
  options: null,
  optional: false,
  runs: null,
  many: false,
  reserved: false,
  description: null,
  at_least: null,
  at_most: null,
  better: null,
  inputs: null,
  outcomes: null,
  outputs: null,
  ...more,
});

const LIMITS = {
  time_ms: 2000,
  memory_mb: 256,
  pids: 128,
  output_mb: 64,
  gpus: 0,
};

/** What exec's forms take to compile a program. */
const PROGRAM = {
  program: port('folder', { runs: true, many: true }),
  language: port('enum', {
    options: [
      'c',
      'cpp',
      'java',
      'kotlin',
      'python',
      'ipynb',
      'javascript',
      'typescript',
      'csharp',
      'rust',
      'r',
      'ruby',
    ],
  }),
  entry: port('text', { optional: true }),
};

/**
 * The palette as the API lists it: exec, its ports in the order it
 * declares them. The editor draws an exec step as the first form
 * holding every port it gives, which here is always the one form.
 */
const PRIMITIVES = [
  {
    ref: 'unicon/exec',
    name: 'exec',
    title: 'Run programs',
    description:
      'Compiles one program, or several linked by pipes, once, runs them under limits, and records how each ended.',
    forms: {
      one: {
        description:
          'Compiles a program once, runs it under limits and records its output, time and memory.',
        outputs_from: 'manifest',
        limits: LIMITS,
        limits_from: {
          time_ms: [
            {
              input: 'cpu_time_limit',
              scale: '2000',
              add: '3000',
              max: null,
              sum: null,
            },
          ],
          memory_mb: [
            {
              input: 'memory_limit',
              scale: '1',
              add: '256',
              max: null,
              sum: null,
            },
          ],
        },
        inputs: {
          ...PROGRAM,
          data: port('named_files', { runs: false, optional: true }),
          manifest: port('file', { runs: false, optional: true }),
          cpu_time_limit: port('number', { optional: true }),
          wall_time_limit: port('number', { optional: true }),
          memory_limit: port('number'),
        },
        outputs: {
          output: port('file'),
          time_ms: port('number'),
          memory_kb: port('number'),
          log: port('text'),
          outcome: port('outcome', { reserved: true }),
        },
      },
      build: {
        description:
          'Compiles a program and runs nothing, so saving a task can check that its programs compile.',
        outputs_from: null,
        limits: { ...LIMITS, time_ms: 1000 },
        limits_from: {},
        inputs: PROGRAM,
        outputs: { log: port('text'), outcome: port('outcome', { reserved: true }) },
      },
    },
  },
] satisfies Schemas['Primitive'][];

async function stubWorkflowApi(page: Page) {
  // The graph draws its inputs, which most of these tests drag wires from.
  await page.addInitScript(
    (key) => localStorage.setItem(key, 'shown'),
    INPUTS_SHOWN_KEY,
  );
  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(body),
    });
  await page.route('**/api/v1/time', (route) =>
    json(route, { now: '2026-10-09T10:00:00Z' } satisfies Schemas['ServerTime']),
  );
  await page.route('**/api/v1/me', (route) =>
    json(route, {
      user: { id: 7, username: 'kenny', name: null, avatar_url: null, email: null },
      roles: [],
      orgs: [],
      contests: [],
      tasks: [],
      workflow_owners: ['kenny'],
      degraded: false,
    } satisfies Schemas['Me']),
  );
  await page.route('**/api/v1/primitives', (route) => json(route, PRIMITIVES));
  await page.route(/\/api\/v1\/workflows$/, (route) => json(route, []));
  await page.route('**/api/v1/workflows/check', (route) =>
    json(route, { problems: [], warnings: [], pipes: [] }),
  );
  await page.route('**/api/v1/workflows/kenny/tuned', (route) =>
    json(route, {
      owner: 'kenny',
      name: 'tuned',
      versions: [],
      editable: true,
      description: '',
      yanked: {},
    }),
  );
  await serveDraft(page, CLASSIC);
  await page.route('**/api/v1/workflows/kenny/tuned/tree**', (route) =>
    json(route, []),
  );
}

/** kenny/tuned's draft read from `text`, each save answered as the server would. */
async function serveDraft(page: Page, text: string) {
  let saves = 0;
  await page.route('**/api/v1/workflows/kenny/tuned/draft', (route) => {
    if (route.request().method() !== 'PUT')
      return route.fulfill({ json: workflowDraftOf(text, 'token-1') });
    const { request } = route.request().postDataJSON() as { request: Values };
    saves += 1;
    return route.fulfill({
      json: {
        request,
        token: `token-${String(saves + 1)}`,
        revision: null,
      } satisfies Schemas['WorkflowDraft'],
    });
  });
}

function handle(page: Page, node: string, id: string): Locator {
  return page.locator(
    `.react-flow__node[data-id="${node}"] .react-flow__handle[data-handleid="${id}"]`,
  );
}

/** A step's box opened, as a person opens it, by its head; a closed box shows no ports. */
async function openBox(page: Page, id: string) {
  const box = page.getByRole('group', { name: `Step ${id}` });
  if ((await box.getAttribute('data-open')) === null)
    await box.getByRole('button', { name: new RegExp(`^${id}`) }).click();
  await expect(box).toHaveAttribute('data-open', 'true');
}

/** A wire dragged with the mouse from one handle to another. */
async function drag(page: Page, from: Locator, to: Locator) {
  await from.scrollIntoViewIfNeeded();
  await from.hover();
  await page.mouse.down();
  await to.scrollIntoViewIfNeeded();
  const box = await to.boundingBox();
  if (box === null) throw new Error('the target handle is not drawn');
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 12 });
  await page.mouse.up();
}

/** Each step's ports as `port: value` lines, one a line. */
function portLines(values: Values): string {
  return ((values['steps'] ?? []) as { with?: Values }[])
    .flatMap((step) => Object.entries(step.with ?? {}))
    .map(([port, value]) =>
      typeof value === 'string'
        ? `${port}: ${value}`
        : `${port}: ${JSON.stringify(value)}`,
    )
    .join('\n');
}

function saveButton(page: Page): Locator {
  return page
    .getByRole('toolbar', { name: 'The workflow' })
    .getByRole('button', { name: 'Save', exact: true });
}

/** The draft's ports as Save sends them, saved from the bar. */
async function written(page: Page): Promise<string> {
  const sent = page.waitForRequest(
    (request) => request.method() === 'PUT' && request.url().endsWith('/draft'),
  );
  await saveButton(page).click();
  const { request } = (await sent).postDataJSON() as { request: Values };
  return portLines(request);
}

/**
 * How far each end of every wire is drawn from the nearest handle of its
 * box, the right kind, up or down: the wires are drawn from the layout's
 * points, the handles where the boxes' CSS puts them, so the two agree only
 * while the heights do. Sideways, a wire ends at the box's edge and the
 * handle sits inside its border. A string the browser runs, since these
 * tests are typed without the DOM's types.
 */
const WIRE_ENDS = `(() => [...document.querySelectorAll('.react-flow__edge')].map((edge) => {
  const [, from, to] = /^Edge from (.+) to (.+)$/.exec(edge.getAttribute('aria-label'));
  const path = edge.querySelector('path.react-flow__edge-path');
  const screen = (at) =>
    new DOMPoint(path.getPointAtLength(at).x, path.getPointAtLength(at).y)
      .matrixTransform(path.getScreenCTM());
  const off = (point, node, kind) => Math.min(...[...document.querySelectorAll(
    '.react-flow__node[data-id="' + node + '"] .react-flow__handle.' + kind,
  )].map((handle) => {
    const box = handle.getBoundingClientRect();
    return Math.abs(box.x + box.width / 2 - point.x) < 3
      ? Math.abs(box.y + box.height / 2 - point.y)
      : Infinity;
  }));
  return {
    wire: from + ' to ' + to,
    start: off(screen(0), from, 'source'),
    end: off(screen(path.getTotalLength()), to, 'target'),
  };
}))()`;

test('with the inputs hidden, a step’s tab sits in the gap before it and pops out its inputs’ boxes', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.addInitScript(
    (key) => localStorage.setItem(key, 'hidden'),
    INPUTS_SHOWN_KEY,
  );
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  const check = page.getByRole('group', { name: 'Step check' });
  const tab = check.getByRole('button', { name: /inputs? of Step check/ });
  await expect(tab).toBeVisible();
  await expect(page.getByRole('group', { name: /^Input / })).toHaveCount(0);

  const ofTab = await tab.boundingBox();
  const ofCheck = await check.boundingBox();
  const ofRun = await page.getByRole('group', { name: 'Step run' }).boundingBox();
  if (ofTab === null || ofCheck === null || ofRun === null)
    throw new Error('the tab and the boxes are drawn');
  expect(ofTab.x + ofTab.width).toBeLessThanOrEqual(ofCheck.x + 1);
  expect(ofTab.x).toBeGreaterThanOrEqual(ofRun.x + ofRun.width);

  // The pointer crosses from the tab to the boxes it pops out, wired to it.
  await tab.hover();
  const answer = page.getByRole('group', { name: 'Input answer' });
  await expect(answer).toBeVisible();
  const ofAnswer = await answer.boundingBox();
  if (ofAnswer === null) throw new Error('the popped-out box is drawn');
  expect(Math.abs(ofAnswer.x + ofAnswer.width + 88 - ofTab.x)).toBeLessThanOrEqual(2);
  await answer.hover();
  await answer.getByRole('button').click();
  await expect(page.getByRole('complementary', { name: 'Inputs' })).toBeVisible();
  await expect(answer).toBeHidden();
});

test('a first step’s tab, with no room on its left, pops its inputs out on its right, wired back to it', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.addInitScript(
    (key) => localStorage.setItem(key, 'hidden'),
    INPUTS_SHOWN_KEY,
  );
  await page.setViewportSize({ width: 1000, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  const tab = page
    .getByRole('group', { name: 'Step build' })
    .getByRole('button', { name: /inputs? of Step build/ });
  await tab.hover();
  const submission = page.getByRole('group', { name: 'Input submission' });
  await expect(submission).toBeVisible();

  const ofTab = await tab.boundingBox();
  const ofBox = await submission.boundingBox();
  if (ofTab === null || ofBox === null)
    throw new Error('the tab and the box are drawn');
  expect(Math.abs(ofTab.x + ofTab.width + 88 - ofBox.x)).toBeLessThanOrEqual(2);
});

test('a version’s box opens in the editor’s drawer, clear of the box, with every field locked', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.route('**/api/v1/workflows/kenny/tuned', (route) =>
    route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({
        owner: 'kenny',
        name: 'tuned',
        versions: ['v1'],
        editable: false,
        description: '',
        yanked: {},
      }),
    }),
  );
  await page.route('**/api/v1/workflows/kenny/tuned/versions/v1', (route) =>
    route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify(workflowVersionOf(CLASSIC)),
    }),
  );
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  const check = page.getByRole('group', { name: 'Step check' });
  await check.getByRole('button', { name: /^check/ }).click();

  const drawer = page.getByRole('complementary', { name: 'Step check' });
  await expect(drawer).toBeVisible();
  await expect(drawer.getByRole('textbox', { name: 'Key' })).toBeDisabled();
  await expect(drawer.getByRole('button', { name: /^Remove/ })).toHaveCount(0);
  await expect(async () => {
    const ofBox = await check.boundingBox();
    const ofDrawer = await drawer.boundingBox();
    if (ofBox === null || ofDrawer === null) throw new Error('both are drawn');
    expect(ofBox.x + ofBox.width).toBeLessThanOrEqual(ofDrawer.x);
  }).toPass();
});

test('every wire meets a handle of its boxes, open, closed and with a problem line', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.route('**/api/v1/workflows/check', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        problems: [{ path: ['steps', 0], message: 'It does not build.', step: null }],
      }),
    }),
  );
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  const build = page.getByRole('group', { name: 'Step build' });
  await expect(build.getByText('It does not build.')).toBeVisible();
  await openBox(page, 'run');

  const ends =
    await page.evaluate<{ wire: string; start: number; end: number }[]>(WIRE_ENDS);
  expect(ends.length).toBeGreaterThan(5);
  for (const { wire, start, end } of ends) {
    expect(start, `${wire}, its start`).toBeLessThanOrEqual(1);
    expect(end, `${wire}, its end`).toBeLessThanOrEqual(1);
  }
});

/** The draft with run's optional entry given, so its port is drawn. */
async function stubGivenEntry(page: Page) {
  await serveDraft(
    page,
    CLASSIC.replace(
      '      cpu_time_limit: ${{ inputs.time_limit }}\n',
      '      cpu_time_limit: ${{ inputs.time_limit }}\n      entry: x\n',
    ),
  );
}

test('a wire dragged onto a port edits the file, and a refused one says why', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await stubGivenEntry(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  await expect(page.getByRole('group', { name: 'Step run' })).toBeVisible();

  // An input's closed box gives its one value from its pin.
  await openBox(page, 'run');
  await drag(
    page,
    handle(page, 'input:time_limit', 'out:*'),
    handle(page, 'step:1', 'in:entry'),
  );
  expect(await written(page)).toContain('entry: ${{ inputs.time_limit }}');

  await openBox(page, 'run');
  await drag(
    page,
    handle(page, 'input:submission', 'out:*'),
    handle(page, 'step:1', 'in:memory_limit'),
  );
  const refused = page.getByRole('alert').filter({
    hasText: 'This takes a number, not a file.',
  });
  await expect(refused).toBeVisible();
  // Nothing changed.
  await expect(saveButton(page)).toBeDisabled();
});

/** The draft with check's program given nothing, so a wire dropped on check goes there. */
async function stubOpenProgram(page: Page) {
  await serveDraft(
    page,
    CLASSIC.replace('      program: ["${{ inputs.checker }}"]\n', ''),
  );
}

test('while a wire is dragged, a number output greys out a file port', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await stubOpenProgram(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  await openBox(page, 'run');
  const check = page.getByRole('group', { name: 'Step check' });

  const from = handle(page, 'step:1', 'out:time_ms');
  await from.scrollIntoViewIfNeeded();
  await from.hover();
  await page.mouse.down();
  const to = await check.boundingBox();
  if (to === null) throw new Error('check is not drawn');
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 12 });
  await expect(check).toHaveAttribute('data-drop', 'refused');
  await expect(check).toHaveAttribute(
    'title',
    'program: This takes a file or a folder, not a number.',
  );
  await page.mouse.up();
  await expect(
    page
      .getByRole('alert')
      .filter({ hasText: 'program: This takes a file or a folder, not a number.' }),
  ).toBeVisible();
  await expect(saveButton(page)).toBeDisabled();
});

test('a wire dropped by the top of a closed box, where links end, goes to a port of the box', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await stubOpenProgram(page);
  // Tall enough that nothing scrolls during the drag.
  await page.setViewportSize({ width: 1600, height: 1400 });
  await page.goto('/workflows/kenny/tuned');
  await openBox(page, 'run');

  await handle(page, 'step:1', 'out:output').hover();
  await page.mouse.down();
  const to = await page.getByRole('group', { name: 'Step check' }).boundingBox();
  if (to === null) throw new Error('check is not drawn');
  await page.mouse.move(to.x + to.width / 2, to.y + 12, { steps: 12 });
  await page.mouse.up();

  const ports = await written(page);
  expect(ports).toContain('program: ["${{ steps.run.output }}"]');
  expect(ports).not.toContain('in: ${{ steps.run.output }}');
});

test('an optional output dropped on a required port is written, and the check says why it is wrong', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await stubOpenProgram(page);
  // exec's output as optional, for this test only.
  const [exec] = PRIMITIVES;
  const one = exec?.forms.one;
  if (exec === undefined || one === undefined) throw new Error('exec has no one form');
  await page.route('**/api/v1/primitives', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          ...exec,
          forms: {
            ...exec.forms,
            one: {
              ...one,
              outputs: { ...one.outputs, output: port('file', { optional: true }) },
            },
          },
        },
      ]),
    }),
  );
  const sentence =
    'That output may be missing, so it can be given only to an optional port.';
  await page.route('**/api/v1/workflows/check', async (route) => {
    const { request } = route.request().postDataJSON() as { request: Values };
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        problems: portLines(request).includes('program: ["${{ steps.run.output }}"]')
          ? [{ path: ['steps', 2, 'with', 'program'], message: sentence, step: null }]
          : [],
      }),
    });
  });
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  await openBox(page, 'run');

  await drag(
    page,
    handle(page, 'step:1', 'out:output'),
    page.getByRole('group', { name: 'Step check' }),
  );

  expect(await written(page)).toContain('program: ["${{ steps.run.output }}"]');
  await expect(page.getByRole('region', { name: 'Problems' })).toContainText(sentence);
  await expect(
    page
      .getByRole('group', { name: 'Step check' })
      .getByRole('note', { name: sentence }),
  ).toBeVisible();
});

test('a refused wire’s message covers no port, and goes on a click, on Escape or by itself', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  await expect(page.getByRole('group', { name: 'Step run' })).toBeVisible();
  const submission = handle(page, 'input:submission', 'out:*');
  const target = handle(page, 'step:1', 'in:memory_limit');
  await openBox(page, 'run');
  const refused = page.getByRole('alert').filter({
    hasText: 'This takes a number, not a file.',
  });

  await drag(page, submission, target);
  await expect(refused).toBeVisible();
  // It sits clear of every port, the refused one marked where it is.
  const said = await refused.boundingBox();
  if (said === null) throw new Error('the message is not drawn');
  // Where a link ends at a box's top is a hidden handle, not a port.
  const ports = page.locator('.react-flow__handle:not([data-handleid="link:in"])');
  for (const port of await ports.all()) {
    const at = await port.boundingBox();
    if (at === null) continue;
    const apart =
      at.x + at.width <= said.x ||
      said.x + said.width <= at.x ||
      at.y + at.height <= said.y ||
      said.y + said.height <= at.y;
    expect(apart).toBe(true);
  }
  await expect(
    page.locator('.react-flow__node[data-id="step:1"]').getByText('✕'),
  ).toBeVisible();

  // A click anywhere puts it away.
  await page
    .getByRole('group', { name: 'Editing' })
    .click({ position: { x: 4, y: 4 } });
  await expect(refused).toBeHidden();

  await drag(page, submission, target);
  await expect(refused).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(refused).toBeHidden();

  // And it fades away by itself.
  await openBox(page, 'run');
  await drag(page, submission, target);
  await expect(refused).toBeVisible();
  await expect(refused).toBeHidden({ timeout: 8_000 });
});

test('a step added from the tray opens in the drawer clear of its box, and is wired by dragging', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  await page
    .getByRole('group', { name: 'Step check' })
    .getByRole('button', { name: /^check/ })
    .click();
  const drawer = page.getByRole('complementary', { name: 'Step check' });
  await expect(drawer).toBeVisible();
  await drawer.getByRole('button', { name: 'Remove the step check' }).click();
  await expect(drawer).toBeHidden();

  await page
    .getByRole('region', { name: 'Primitives' })
    .getByRole('button', { name: 'Run programs' })
    .click();
  const added = page.getByRole('group', { name: 'Step exec' });
  await expect(added).toBeVisible();
  const opened = page.getByRole('complementary', { name: 'Step exec' });
  // The box stands clear of the drawer over the right of the window.
  const box = await added.boundingBox();
  const over = await opened.boundingBox();
  expect(box !== null && over !== null && box.x + box.width <= over.x).toBe(true);

  await page.keyboard.press('Escape');
  await expect(opened).toBeHidden();
  // A step's output, from its box opened, onto the closed box: no input is
  // called output, so it goes to the first given nothing.
  await openBox(page, 'run');
  await drag(page, handle(page, 'step:1', 'out:output'), added);
  expect(await written(page)).toContain('program: ["${{ steps.run.output }}"]');
  // A port that takes many keeps its wire and adds the next.
  await openBox(page, 'exec');
  await drag(
    page,
    handle(page, 'input:submission', 'out:*'),
    handle(page, 'step:2', 'in:program'),
  );
  expect(await written(page)).toContain(
    'program: ["${{ steps.run.output }}","${{ inputs.submission }}"]',
  );
});

test('a lifted wire moves to the port it is dropped on, or clears its port on nothing, and a wire dropped on a closed box finds its port', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await stubGivenEntry(page);
  await page.setViewportSize({ width: 1600, height: 1400 });
  await page.goto('/workflows/kenny/tuned');
  const run = page.getByRole('group', { name: 'Step run' });
  await expect(run).toBeVisible();

  // A pin that gives several outputs starts no wire: a click there is a
  // click on the box, which opens it to choose one.
  await handle(page, 'step:1', 'out:*').click({ force: true });
  await expect(run).toHaveAttribute('data-open', 'true');

  /** The wire into `port` of run, lifted by its end and dropped at (x, y). */
  const lift = async (port: string, x: number, y: number) => {
    const end = await handle(page, 'step:1', `in:${port}`).boundingBox();
    if (end === null) throw new Error(`no handle for ${port}`);
    await page.mouse.move(end.x - 3, end.y + end.height / 2);
    await page.mouse.down();
    await page.mouse.move(x, y, { steps: 12 });
    await page.mouse.up();
  };
  const entry = await handle(page, 'step:1', 'in:entry').boundingBox();
  if (entry === null) throw new Error('no handle for entry');
  await lift('memory_limit', entry.x + entry.width / 2, entry.y + entry.height / 2);
  const moved = await written(page);
  expect(moved).toContain('entry: ${{ inputs.memory_limit }}');
  expect(moved).not.toContain('memory_limit: ${{ inputs.memory_limit }}');

  const face = await run.boundingBox();
  if (face === null) throw new Error('run is not drawn');
  await lift('entry', face.x - 44, face.y + face.height - 10);
  expect(await written(page)).not.toContain('entry: ${{ inputs.memory_limit }}');

  // Closed, the box takes a wire anywhere on it, to the input of its name,
  // and while the wire is dragged says which boxes would take it.
  await run.getByRole('button', { name: /^run/ }).click();
  await expect(run).not.toHaveAttribute('data-open');
  const pin = handle(page, 'input:memory_limit', 'out:*');
  await pin.hover();
  const closed = await run.boundingBox();
  if (closed === null) throw new Error('run is not drawn');
  await page.mouse.down();
  await page.mouse.move(closed.x + 40, closed.y + closed.height - 20, { steps: 12 });
  await expect(run).toHaveAttribute('data-drop', 'offered');
  await expect(page.getByRole('group', { name: 'Step check' })).toHaveAttribute(
    'data-drop',
    'offered',
  );
  await page.mouse.up();
  expect(await written(page)).toContain('memory_limit: ${{ inputs.memory_limit }}');

  // Else to the first input given nothing.
  await openBox(page, 'build');
  await drag(page, handle(page, 'step:0', 'out:log'), run);
  expect(await written(page)).toContain('entry: ${{ steps.build.log }}');

  // Refused, it names the port it would have gone to, which the box hides.
  await drag(page, handle(page, 'input:time_limit', 'out:*'), run);
  await expect(
    page.getByRole('alert').filter({
      hasText: 'manifest: This takes a file, not a number.',
    }),
  ).toBeVisible();
});

/** Counts the wires taken off the page from now on, each by the SVG it is drawn in. */
const WATCH_WIRES = `(() => {
  window.wiresGone = 0;
  new MutationObserver((changes) => {
    for (const node of changes.flatMap(({ removedNodes }) => [...removedNodes]))
      if (node.querySelector?.('.react-flow__edge')) window.wiresGone += 1;
  }).observe(document.querySelector('.react-flow'), { childList: true, subtree: true });
})()`;

test('every wire stays drawn while one is dragged, so a quick drop finds its port', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  await openBox(page, 'run');
  await expect(page.locator('.react-flow__edge')).toHaveCount(11);

  await page.evaluate(WATCH_WIRES);
  await drag(
    page,
    handle(page, 'input:time_limit', 'out:*'),
    handle(page, 'step:1', 'in:memory_limit'),
  );
  expect(await written(page)).toContain('memory_limit: ${{ inputs.time_limit }}');
  // The wire it took the place of, and no other.
  expect(await page.evaluate('window.wiresGone')).toBe(1);
});

test('an output given another key keeps its wire', async ({ page }) => {
  await stubWorkflowApi(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  const wire = (key: string) =>
    page.locator(`.react-flow__edge[data-id$=">outputs:${key}"]`);
  await expect(wire('log')).toHaveCount(1);

  await page
    .locator('.react-flow__node[data-id="outputs"]')
    .getByText('Outputs')
    .click();
  const key = page.getByRole('textbox', { name: 'Key' });
  await key.fill('said');
  await key.press('Enter');
  await expect(wire('said')).toHaveCount(1);
  await expect(wire('log')).toHaveCount(0);
});

test('only a wire that is a port’s whole value or one of its list, into an open box, can be lifted', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  const draft = CLASSIC.replace(
    '        input: ${{ inputs.input }}\n',
    '        input: ${{ inputs.input }}\n        answer: ${{ inputs.answer }}\n        given: ${{ steps.build.log }}\n',
  ).replace(
    '      program: ["${{ inputs.submission }}"]\n      language: ${{ inputs.language }}\n      data:',
    '      program:\n        - ${{ inputs.submission }}\n        - ${{ inputs.checker }}\n      language: ${{ inputs.language }}\n      data:',
  );
  await serveDraft(page, draft);
  await page.goto('/workflows/kenny/tuned');
  // The handle React Flow draws at a wire's end that lifts it.
  const lifts = (from: string) =>
    page.locator(
      `.react-flow__edge[aria-label="Edge from ${from} to step:1"] .react-flow__edgeupdater-target`,
    );
  await expect(page.getByRole('group', { name: 'Step run' })).toBeVisible();
  // Closed, every wire ends on the one pin, and none is lifted from there.
  await expect(lifts('input:time_limit')).toHaveCount(0);

  await openBox(page, 'run');
  await expect(lifts('input:time_limit')).toHaveCount(1);
  await expect(lifts('input:checker')).toHaveCount(1);
  // One of the values a mapping holds is changed in the drawer.
  await expect(lifts('input:answer')).toHaveCount(0);
  await expect(lifts('step:0')).toHaveCount(0);

  // Lifted off onto nothing, one wire of a list goes and the other stays.
  const run = await page.getByRole('group', { name: 'Step run' }).boundingBox();
  if (run === null) throw new Error('run is not drawn');
  await lifts('input:checker').hover({ force: true });
  await page.mouse.down();
  await page.mouse.move(run.x - 44, run.y + run.height - 10, { steps: 12 });
  await page.mouse.up();
  expect(await written(page)).toContain('program: ["${{ inputs.submission }}"]');
});

test('a step added below the window is scrolled into it', async ({ page }) => {
  await stubWorkflowApi(page);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  await expect(page.getByRole('group', { name: 'Step run' })).toBeVisible();

  await page
    .getByRole('region', { name: 'Primitives' })
    .getByRole('button', { name: 'Run programs' })
    .click();
  const added = page.getByRole('group', { name: 'Step exec' });
  await expect(added).toBeVisible();
  // Up or down the page as well as sideways in the frame, the whole box in the window.
  await expect
    .poll(async () => {
      const box = await added.boundingBox();
      return box !== null && box.y >= 0 && box.y + box.height <= 1000;
    })
    .toBe(true);
});

test('the graph stands at its actual size and slides sideways in its frame', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.setViewportSize({ width: 1000, height: 800 });
  await page.goto('/workflows/kenny/tuned');
  await expect(page.getByRole('group', { name: 'Step run' })).toBeVisible();

  expect(await page.locator('.react-flow__viewport').getAttribute('style')).toContain(
    'scale(1)',
  );
  const widths = await page.evaluate<[number, number]>(`(() => {
    const frame = document.querySelector('.react-flow').parentElement.parentElement;
    return [frame.scrollWidth, frame.clientWidth];
  })()`);
  expect(widths[0]).toBeGreaterThan(widths[1]);
  const pageWidths = await page.evaluate<[number, number]>(
    '[document.documentElement.scrollWidth, document.documentElement.clientWidth]',
  );
  expect(pageWidths[0]).toBe(pageWidths[1]);
  await expect(page.locator('.react-flow__attribution')).toHaveCount(0);
});

test('the frame shades an edge with more of the graph past it, and a selected box moves only from under the drawer', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/workflows/kenny/tuned');
  await expect(page.getByRole('group', { name: 'Step run' })).toBeVisible();
  // The frame's edges, and how far the graph has slid in it.
  const edges = page.locator('.react-flow').locator('xpath=../../..');
  const slid = () =>
    page.evaluate<number>(
      "document.querySelector('.react-flow').parentElement.parentElement.scrollLeft",
    );
  await expect(edges).toHaveAttribute('data-more-right', '');
  await expect(edges).not.toHaveAttribute('data-more-left', '');

  // A box in view, clear of where the drawer opens, leaves the graph still.
  await openBox(page, 'build');
  expect(await slid()).toBe(0);

  // One the drawer would cover slides out from under it.
  await openBox(page, 'check');
  await expect.poll(slid).toBeGreaterThan(0);
  const check = await page.getByRole('group', { name: 'Step check' }).boundingBox();
  const drawer = await page
    .getByRole('complementary', { name: 'Step check' })
    .boundingBox();
  expect(check !== null && drawer !== null && check.x + check.width <= drawer.x).toBe(
    true,
  );
  await expect(edges).toHaveAttribute('data-more-left', '');

  // Slid back by hand, an edit leaves the graph where it was put.
  await page.evaluate(
    "document.querySelector('.react-flow').parentElement.parentElement.scrollLeft = 0",
  );
  await expect.poll(slid).toBe(0);
  const name = page
    .getByRole('complementary', { name: 'Step check' })
    .getByRole('textbox', { name: 'Key' });
  await name.fill('verdict');
  await name.press('Enter');
  await expect(page.getByRole('group', { name: 'Step verdict' })).toBeVisible();
  expect(await slid()).toBe(0);
});

test('every port of a step opens its menu with the mouse', async ({ page }) => {
  await stubWorkflowApi(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  await expect(page.getByRole('group', { name: 'Step run' })).toBeVisible();

  for (const [step, port] of [
    ['build', 'program'],
    ['build', 'language'],
    ['run', 'program'],
    ['run', 'data'],
    ['check', 'data'],
  ] as const) {
    await openBox(page, step);
    await page.getByRole('button', { name: `The port ${port} of ${step}` }).click();
    await expect(
      page.getByRole('menu', { name: `The port ${port} of ${step}` }),
    ).toBeVisible();
    await page.keyboard.press('Escape');
  }
  await openBox(page, 'run');
  await page.getByRole('button', { name: 'The output time_ms of run' }).click();
  await expect(
    page.getByRole('menuitem', { name: 'Name it as an output' }),
  ).toBeVisible();
});

test('what a port says stays on its own row, cut short, and is whole on hover', async ({
  page,
}) => {
  await stubWorkflowApi(page);
  await page.goto('/workflows/kenny/tuned');
  await openBox(page, 'run');
  const row = page
    .getByRole('group', { name: 'Step run' })
    .getByTitle(/^cpu_time_limit · number · .*time_limit from the inputs$/);
  const said = row.getByText(/^number · /);
  const [line, text] = await Promise.all([row.boundingBox(), said.boundingBox()]);
  if (line === null || text === null) throw new Error('The row is not drawn.');
  expect(text.height).toBeLessThan(line.height);
  expect(text.x + text.width).toBeLessThanOrEqual(line.x + line.width);
});

test('a box opens two levels in, and a problem opens the step inside', async ({
  page,
}) => {
  const json = (route: Route, body: unknown) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(body),
    });
  const draft = 'steps:\n  - {id: build, use: kenny/inner@v1}\n';
  const inner = 'steps:\n  - {id: compile, use: kenny/deep@v1}\n';
  const deep = 'steps:\n  - {id: link, use: unicon/exec}\n';
  const box = {
    inputs: [
      {
        name: 'source',
        type: 'folder',
        optional: false,
        options: null,
        title: null,
        unit: null,
        accepts: ['file', 'folder'],
      },
    ],
    outputs: [
      {
        name: 'program',
        type: 'file',
        title: null,
        unit: null,
        at_least: null,
        at_most: null,
        better: null,
      },
    ],
    newer_version: null,
    description: null,
  };
  await page.route('**/api/v1/time', (route) =>
    json(route, { now: '2026-10-09T10:00:00Z' } satisfies Schemas['ServerTime']),
  );
  await page.route('**/api/v1/me', (route) =>
    json(route, {
      user: { id: 7, username: 'kenny', name: null, avatar_url: null, email: null },
      roles: [],
      orgs: [],
      contests: [],
      tasks: [],
      workflow_owners: ['kenny'],
      degraded: false,
    } satisfies Schemas['Me']),
  );
  await page.route('**/api/v1/primitives', (route) => json(route, PRIMITIVES));
  await page.route(/\/api\/v1\/workflows$/, (route) =>
    json(route, [
      {
        owner: 'kenny',
        name: 'inner',
        versions: ['v1'],
        editable: true,
        description: '',
        yanked: {},
      },
      {
        owner: 'kenny',
        name: 'deep',
        versions: ['v1'],
        editable: true,
        description: '',
        yanked: {},
      },
    ]),
  );
  await page.route('**/api/v1/workflows/check', (route) =>
    json(route, {
      problems: [
        { path: ['steps', 0], message: 'The link failed.', step: 'build/compile/link' },
      ],
    }),
  );
  await page.route('**/api/v1/workflows/kenny/tuned', (route) =>
    json(route, {
      owner: 'kenny',
      name: 'tuned',
      versions: [],
      editable: true,
      description: '',
      yanked: {},
    }),
  );
  await serveDraft(page, draft);
  await page.route('**/api/v1/workflows/kenny/tuned/tree**', (route) =>
    json(route, []),
  );
  await page.route(/\/versions\/[^/]+\/box$/, (route) => {
    const newer = route.request().url().includes('/inner/') ? 'v2' : null;
    return json(route, { ...box, newer_version: newer });
  });
  await page.route(/\/versions\/v1$/, (route) =>
    json(
      route,
      workflowVersionOf(route.request().url().includes('/inner/') ? inner : deep),
    ),
  );

  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto('/workflows/kenny/tuned');
  await expect(page.getByRole('group', { name: 'Step build' })).toBeVisible();
  // Its problem stands on the line under its head, before that v2 is out.
  await expect(
    page
      .getByRole('group', { name: 'Step build' })
      .getByRole('note', { name: 'The link failed.' }),
  ).toBeVisible();
  await page
    .getByRole('region', { name: 'Problems' })
    .getByRole('button', { name: 'Step build' })
    .click();
  await expect(page.getByRole('group', { name: 'Step link' })).toBeVisible();
  const crumbs = page.getByRole('navigation', { name: 'Inside the workflow' });
  await expect(crumbs.getByText('compile')).toHaveAttribute('aria-current', 'page');
  await crumbs.getByRole('button', { name: 'tuned' }).click();
  await expect(page.getByRole('group', { name: 'Step build' })).toBeVisible();
  await page.getByRole('button', { name: 'Open build' }).click();
  await expect(page.getByRole('group', { name: 'Step compile' })).toBeVisible();
  await page.getByRole('button', { name: 'Open compile' }).click();
  await expect(page.getByRole('group', { name: 'Step link' })).toBeVisible();
  await crumbs.getByRole('button', { name: 'build' }).click();
  await expect(page.getByRole('group', { name: 'Step compile' })).toBeVisible();
});
