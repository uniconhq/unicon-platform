import { mkdir, writeFile } from 'node:fs/promises';
import { createServer, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import { dirname } from 'node:path';
import { expect, test, type Page, type Route } from '@playwright/test';
import type { components } from '../src/api/schema';

type Schemas = components['schemas'];

/**
 * The entrant submitting from a task page against the dev server with the
 * API and the object store stubbed, so it needs no backend: the panel shows a
 * drop zone per file input and a choice per enum, a file goes to the store as
 * the slot says, a folder's files by their paths in it, and one submission
 * comes of them, the list follows it from queued to its outcome, a submission
 * opens with what the task shows of it and the files it was made with to
 * download, and each refusal is said in the server's words.
 * The stub keeps just enough state for each answer to follow from the last.
 */
const TASK = '/api/v1/orgs/acme/contests/spring/tasks/sum';
const OPEN = { released: true, visible: true, open: true, closed: null };

const input = (overrides: Partial<Schemas['InputField']>): Schemas['InputField'] => ({
  id: 'submission',
  type: 'file',
  label: 'Your solution',
  options: null,
  default: null,
  min: null,
  max: null,
  max_size: 10485760,
  parts: null,
  ...overrides,
});

const LANGUAGE = input({
  id: 'language',
  type: 'enum',
  label: 'Language',
  options: [
    { id: 'python', name: 'Python' },
    { id: 'cpp', name: 'C++' },
  ],
});

const THREE_INPUTS = [
  input({}),
  LANGUAGE,
  input({ id: 'program', type: 'folder', label: 'Your program' }),
];

const queued = {
  id: '5d2f0c1e-0000-4000-8000-000000000001',
  attempt: 1,
  status: 'queued',
  reason: null,
  limit: null,
  compiled: null,
  once: { reports: {}, outcomes: {}, texts: {} },
  inputs: {},
  reveal_at: null,
  run_values: [],
  runs: [],
} satisfies Schemas['Result'];

const runOf = (overrides: Partial<Schemas['RunShown']>): Schemas['RunShown'] => ({
  group: 'samples',
  place: 1,
  id: null,
  dropped: false,
  key: { seed: 1 },
  state: null,
  reports: [],
  outcomes: [],
  texts: {},
  ...overrides,
});

/** A text written once, such as a compile log, read when it is opened. */
const LOG = { log: { name: null, output: null } } satisfies Record<
  string,
  Schemas['TextRef']
>;

const graded = {
  ...queued,
  status: 'graded',
  compiled: 1,
  once: { reports: {}, outcomes: {}, texts: LOG },
  runs: [
    runOf({ reports: [{ title: 'Run time', unit: 'ms', number: '12' }] }),
    runOf({
      place: 2,
      key: {},
      reports: [{ title: 'Run time', unit: 'ms', number: '30' }],
      outcomes: [{ title: 'verdict', word: 'wrong_answer', colour: 'red' }],
      texts: { detail: { name: null, output: null } },
    }),
  ],
} satisfies Schemas['Result'];

type Submission = Schemas['Submission'];

type State = {
  inputs: Schemas['InputField'][];
  submissions: Submission[];
  /** Every submission's grading has ended, so each read says so. */
  statement: string;
  graded: boolean;
  /** Each slot asked for, as the browser described its file. */
  slots: { input: string; filename: string; part?: number }[];
  /** Each file put through the upload door, as its bytes arrived. */
  sent: string[];
  completed: unknown[];
  submits: { idempotency_key: string; inputs: unknown }[];
  refusal: { status: number; code: string; extra: Record<string, unknown> } | null;
  /** Forgejo already holds the file, so the slot has nothing to send. */
  alreadyHeld: boolean;
  /** Replaces an opened submission's grading from the second read of it. */
  later: Schemas['Result'] | null;
  detailReads: number;
  /** What each text of an opened submission holds, by name, read when it is shown. */
  texts: Record<string, string>;
  /** The runs and settings the task's page shows before any submission. */
  runs: Schemas['TaskRun'][];
  shownInputs: Record<string, unknown>;
  /** Each shown input's files asked for, by the path below the task. */
  filesAsked: string[];
};

async function stubApi(page: Page, overrides: Partial<State> = {}): Promise<State> {
  const state: State = {
    inputs: [input({}), LANGUAGE],
    submissions: [],
    statement: '# Sum\n\nPrint the sum of two numbers.\n',
    graded: false,
    slots: [],
    sent: [],
    completed: [],
    submits: [],
    refusal: null,
    alreadyHeld: false,
    later: null,
    detailReads: 0,
    texts: { log: 'Compiled cleanly.', detail: 'Expected 3, got 4.' },
    runs: [],
    shownInputs: {},
    filesAsked: [],
    ...overrides,
  };
  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(body),
    });

  await page.route('**/api/v1/time', (route) =>
    json(route, { now: '2026-09-29T10:00:00Z' } satisfies Schemas['ServerTime']),
  );
  await page.route('**/api/v1/auth/register-url', (route) =>
    json(route, { url: null } satisfies Schemas['RegisterUrl']),
  );
  await page.route('**/api/v1/auth/forgejo-url', (route) =>
    json(route, {
      url: 'http://forgejo.localhost:8080',
    } satisfies Schemas['ForgejoUrl']),
  );
  await page.route('**/api/v1/me', (route) =>
    json(route, {
      user: {
        id: 20,
        username: 'carol',
        name: 'Carol',
        avatar_url: null,
        email: 'carol@example.org',
      },
      roles: [],
      orgs: [],
      contests: [],
      tasks: [],
      workflow_owners: ['carol'],
      degraded: false,
    } satisfies Schemas['Me']),
  );

  await page.route('**/-/uploads/*', async (route) => {
    state.sent.push(route.request().postData() ?? '');
    return route.fulfill({ status: 200 });
  });

  await page.route(`**${TASK}/**`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.slice(TASK.length);

    if (path === '/page') {
      return json(route, {
        name: 'sum',
        label: 'A',
        title: 'Sum of Two',
        statement: state.statement,
        submissions: { max: 50, rate: { count: 1, per: 30 } },
        inputs: state.inputs,
        release: OPEN,
        due: null,
        closes: '2026-09-29T12:00:00Z',
        marks: null,
        runs: state.runs,
        shown_inputs: state.shownInputs,
      } satisfies Schemas['TaskPage']);
    }
    if (path === '/uploads') {
      state.slots.push(request.postDataJSON() as State['slots'][number]);
      const number = state.completed.length + 1;
      const id = `00000000-0000-4000-8000-00000000000${number}`;
      return json(
        route,
        {
          id,
          url: state.alreadyHeld ? null : `/-/uploads/${id}`,
          ready: state.alreadyHeld,
          expires_at: '2026-09-29T10:15:00Z',
        } satisfies Schemas['Slot'],
        201,
      );
    }
    const completing = /^\/uploads\/([^/]+)\/complete$/.exec(path);
    if (completing !== null) {
      state.completed.push(request.postDataJSON());
      return json(route, {
        id: completing[1] ?? '',
        input: 'submission',
        filename: 'main.py',
        content_type: null,
        size: 1,
        sha256: 'ab',
        status: 'verified',
      } satisfies Schemas['Upload']);
    }
    if (path === '/submissions' && request.method() === 'POST') {
      if (request.headers()['x-unicon-user'] !== '20')
        return json(route, { code: 'user_changed', status: 409, title: '' }, 409);
      const body = request.postDataJSON() as State['submits'][number];
      state.submits.push(body);
      if (state.refusal !== null) {
        const { status, code, extra } = state.refusal;
        return route.fulfill({
          status,
          contentType: 'application/problem+json',
          body: JSON.stringify({
            type: 'about:blank',
            title: code,
            status,
            detail: code,
            code,
            ...extra,
          }),
        });
      }
      const made: Submission = {
        number: state.submissions.length + 1,
        submitted_at: new Date().toISOString(),
        grading: queued,
      };
      state.submissions.push(made);
      return json(route, made, 201);
    }
    if (path === '/submissions') {
      const newest = [...state.submissions].reverse();
      return json(
        route,
        state.graded ? newest.map((made) => ({ ...made, grading: graded })) : newest,
      );
    }
    const one = /^\/submissions\/(\d+)$/.exec(path);
    if (one !== null) {
      const found = state.submissions.find((entry) => entry.number === Number(one[1]));
      if (found === undefined)
        return route.fulfill({ status: 404, body: 'not stubbed' });
      state.detailReads += 1;
      const grading =
        state.later !== null && state.detailReads > 2 ? state.later : found.grading;
      return json(route, { ...found, grading });
    }
    // A shown input's files: a setting's, or a run's on the task's page or
    // in a submission's result, each through its own route.
    if (/^(\/submissions\/\d+)?(\/runs\/[^/]+\/\d+)?\/inputs\/[^/]+$/.test(path)) {
      state.filesAsked.push(path);
      return json(route, {
        files: [{ path: null, download: `/-/downloads/acme/spring/sum${path}` }],
      } satisfies Schemas['ShownInputFiles']);
    }
    if (/^\/submissions\/\d+\/text$/.test(path)) {
      const name = new URL(request.url()).searchParams.get('name') ?? '';
      return route.fulfill({
        status: 200,
        contentType: 'text/plain',
        body: state.texts[name] ?? '',
      });
    }
    if (/^\/submissions\/\d+\/files$/.test(path)) {
      return json(route, {
        number: 1,
        inputs: {
          submission: {
            files: [
              {
                path: 'files/submission/main.cpp',
                href: '/-/downloads/acme/spring/sum/1/files/submission/main.cpp',
              },
            ],
            value: null,
            parts: null,
          },
          language: { files: [], value: 'cpp', parts: null },
        },
      } satisfies Schemas['SubmittedFiles']);
    }
    return route.fulfill({ status: 404, body: 'not stubbed' });
  });
  return state;
}

/**
 * The server's live events. A stubbed answer is sent whole and ended, so a
 * server of the test's own holds the stream open.
 */
async function stubLive(page: Page) {
  const streams = new Set<ServerResponse>();
  const server = createServer((request, response) => {
    response.writeHead(200, { 'content-type': 'text/event-stream' });
    response.write('retry: 5000\n\n');
    streams.add(response);
    request.on('close', () => streams.delete(response));
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address() as AddressInfo;
  await page.route('**/api/v1/live', (route) =>
    route.continue({ url: `http://127.0.0.1:${String(port)}/` }),
  );
  page.on('close', () => {
    server.closeAllConnections();
    server.close();
  });
  return (kind: string) => {
    for (const stream of streams) stream.write(`event: ${kind}\ndata: 1\n\n`);
  };
}

const PAGE = '/contests/acme/spring/tasks/sum';

test('a task with a file, a choice and a folder shows a field for each', async ({
  page,
}) => {
  await stubApi(page, { inputs: THREE_INPUTS });
  await page.goto(PAGE);

  const form = page.getByRole('form', { name: 'Submit' });
  await expect(form.locator('input[type="file"]')).toHaveCount(3);
  await expect(form.getByLabel('Your solution', { exact: true })).toBeAttached();
  await expect(form.getByLabel('Your program', { exact: true })).toHaveAttribute(
    'multiple',
  );
  await expect(
    form.getByLabel('Your program: a folder', { exact: true }),
  ).toHaveAttribute('webkitdirectory');
  await expect(form.getByRole('combobox', { name: 'Language' })).toBeVisible();
});

test('a task whose enum has one option says which, with nothing to choose', async ({
  page,
}) => {
  await stubApi(page, {
    inputs: [
      input({}),
      { ...LANGUAGE, label: 'language', options: [{ id: 'python', name: 'Python' }] },
    ],
  });
  await page.goto(PAGE);

  const form = page.getByRole('form', { name: 'Submit' });
  await expect(form.getByText('language: python')).toBeVisible();
  await expect(form.getByRole('combobox')).toHaveCount(0);
});

test('a full pass sends the files as the slot says and makes one submission', async ({
  page,
}, testInfo) => {
  const folder = testInfo.outputPath('program');
  for (const [path, content] of [
    ['Main.java', 'class Main {}\n'],
    ['lib/Util.java', 'class Util {}\n'],
  ] as const) {
    const file = `${folder}/${path}`;
    await mkdir(dirname(file), { recursive: true });
    await writeFile(file, content);
  }
  const state = await stubApi(page, { inputs: THREE_INPUTS });
  const tell = await stubLive(page);
  await page.goto(PAGE);

  const form = page.getByRole('form', { name: 'Submit' });
  await form.getByLabel('Your solution', { exact: true }).setInputFiles({
    name: 'main.py',
    mimeType: 'text/x-python',
    buffer: Buffer.from('print(sum(map(int, input().split())))\n'),
  });
  await form
    .getByLabel('Your program: a folder', { exact: true })
    .setInputFiles(folder);
  await expect(form.getByLabel('Your program: files chosen')).toContainText(
    'lib/Util.java',
  );
  await form.getByRole('combobox', { name: 'Language' }).selectOption('python');
  await form.getByRole('button', { name: 'Submit' }).dblclick();

  await expect(page.getByText('Submitted as #1.')).toBeVisible();
  expect(state.slots.map((slot) => `${slot.input}:${slot.filename}`).sort()).toEqual([
    'program:Main.java',
    'program:lib/Util.java',
    'submission:main.py',
  ]);
  expect(state.submits).toHaveLength(1);
  expect(state.submits[0]?.idempotency_key).toMatch(/^[A-Za-z0-9_-]{8,128}$/);
  expect(state.submits[0]?.inputs).toEqual({
    submission: { uploads: ['00000000-0000-4000-8000-000000000001'] },
    language: { uploads: [], value: 'python' },
    program: {
      uploads: [
        '00000000-0000-4000-8000-000000000002',
        '00000000-0000-4000-8000-000000000003',
      ],
    },
  });

  // One PUT per file, the file itself as the body and nothing around it.
  expect(state.sent).toHaveLength(3);

  const list = page.getByRole('table', { name: 'Your submissions' });
  await expect(list.getByText('QUEUED')).toBeVisible();
  state.graded = true;
  tell('grading');
  await expect(list.getByText('GRADED')).toBeVisible();
});

test('a file Forgejo already holds is submitted without being sent', async ({
  page,
}) => {
  // The commit names bytes by their hash, so a file Forgejo has is one it
  // needs no copy of: the slot comes back ready and the browser sends nothing.
  const state = await stubApi(page, { alreadyHeld: true });
  await page.goto(PAGE);

  await page.getByLabel('Your solution', { exact: true }).setInputFiles({
    name: 'main.py',
    mimeType: 'text/x-python',
    buffer: Buffer.from('0123456789'),
  });
  await page.getByRole('combobox', { name: 'Language' }).selectOption('cpp');
  await page.getByRole('button', { name: 'Submit' }).click();

  await expect(page.getByText('Submitted as #1.')).toBeVisible();
  expect(state.sent).toEqual([]);
  expect(state.completed).toHaveLength(1);
});

test('a submission opens with its runs and its log, read when it is shown', async ({
  page,
}) => {
  await stubApi(page, {
    submissions: [
      {
        number: 1,
        submitted_at: '2026-09-29T09:30:00Z',
        grading: graded,
      },
    ],
  });
  await page.goto(PAGE);

  await page.getByRole('link', { name: '#1' }).click();
  await expect(page).toHaveURL(/\?submission=1$/);
  const detail = page.getByRole('region', { name: 'Submission 1' });
  const samples = detail.getByRole('region', { name: 'Group samples' });
  await expect(samples.getByText('seed 1')).toBeVisible();
  await expect(
    samples.getByRole('columnheader', { name: 'Run time (ms)' }),
  ).toBeVisible();
  await expect(samples.getByRole('cell', { name: '30', exact: true })).toBeVisible();
  await expect(samples.getByText('wrong_answer', { exact: true })).toBeVisible();
  await samples.getByRole('button', { name: 'Show detail' }).click();
  await expect(samples.getByLabel('detail', { exact: true })).toHaveText(
    'Expected 3, got 4.',
  );
  await detail.getByRole('button', { name: 'Show log' }).click();
  await expect(detail.getByLabel('log', { exact: true })).toHaveText(
    'Compiled cleanly.',
  );
});

test('a submission that did not compile says so, with its log', async ({ page }) => {
  await stubApi(page, {
    texts: { log: 'main.cpp:1: error' },
    submissions: [
      {
        number: 1,
        submitted_at: '2026-09-29T09:30:00Z',
        grading: {
          ...queued,
          status: 'graded',
          // A compile that stopped it, as the server says once a run is shown.
          compiled: 0,
          once: { reports: {}, outcomes: {}, texts: LOG },
          runs: [],
        },
      },
    ],
  });
  await page.goto(`${PAGE}?submission=1`);

  await expect(
    page.getByRole('table', { name: 'Your submissions' }).getByText('GRADED'),
  ).toBeVisible();
  const detail = page.getByRole('region', { name: 'Submission 1' });
  await detail.getByRole('button', { name: 'Show log' }).click();
  await expect(detail.getByLabel('log', { exact: true })).toHaveText(
    'main.cpp:1: error',
  );
  await expect(detail.getByLabel('Facts', { exact: true })).toHaveText(
    /Whether it compiled\s*No/,
  );
  await expect(detail.getByRole('table')).toHaveCount(0);
});

test('a submission whose grading failed on Unicon’s side reads as delayed', async ({
  page,
}) => {
  await stubApi(page, {
    submissions: [
      {
        number: 1,
        submitted_at: '2026-09-29T09:30:00Z',
        grading: { ...queued, status: 'delayed' },
      },
    ],
  });
  await page.goto(`${PAGE}?submission=1`);

  const list = page.getByRole('table', { name: 'Your submissions' });
  await expect(list.getByText('GRADING DELAYED')).toBeVisible();
  const detail = page.getByRole('region', { name: 'Submission 1' });
  await expect(detail.getByText('GRADING DELAYED')).toBeVisible();
  await expect(
    detail.getByText(
      "A problem on Unicon's side. Nothing is lost, and it does not use up a submission.",
    ),
  ).toBeVisible();
  await expect(detail.getByRole('table')).toHaveCount(0);
});

test('an earlier submission lists its files, each a download through the door', async ({
  page,
}) => {
  await stubApi(page, {
    submissions: [
      {
        number: 1,
        submitted_at: '2026-09-29T09:30:00Z',
        grading: graded,
      },
    ],
  });
  await page.goto(`${PAGE}?submission=1`);

  await expect(page.getByRole('link', { name: 'main.cpp' })).toHaveAttribute(
    'href',
    '/-/downloads/acme/spring/sum/1/files/submission/main.cpp',
  );
});

const REFUSALS: [string, number, Record<string, unknown>, string][] = [
  ['task_closed', 403, { reason: 'closed' }, 'task_closed'],
  ['archived', 403, {}, 'archived'],
  ['not_approved', 403, {}, 'not_approved'],
  ['submission_limit', 409, { limit: 50 }, 'submission_limit'],
  [
    'rate_limited',
    429,
    { rate: '1 per 30s', retry_at: '2999-09-29T10:00:30Z' },
    'rate_limited',
  ],
  [
    'too_large',
    413,
    { limit: 1048576, input: 'submission' },
    'Too large: Your solution',
  ],
  ['upload_not_yours', 404, { uploads: [] }, 'upload_not_yours'],
  ['upload_not_ready', 409, { uploads: [] }, 'upload_not_ready'],
  [
    'invalid_inputs',
    422,
    {
      errors: [{ input: 'submission', message: 'This input takes exactly one file.' }],
    },
    'Your solution: This input takes exactly one file.',
  ],
];

test('each refusal is said in the server’s words, and the files stay to send again', async ({
  page,
}) => {
  const state = await stubApi(page);
  await page.goto(PAGE);
  await page.getByLabel('Your solution', { exact: true }).setInputFiles({
    name: 'main.py',
    mimeType: 'text/x-python',
    buffer: Buffer.from('print(1)\n'),
  });
  await page.getByRole('combobox', { name: 'Language' }).selectOption('python');

  for (const [code, status, extra, sentence] of REFUSALS) {
    state.refusal = { status, code, extra };
    await page.getByRole('button', { name: 'Submit' }).click();
    const alert = page.getByRole('alert');
    await expect(alert, code).toContainText('Couldn’t submit');
    await expect(alert, code).toContainText(sentence);
    await expect(page.getByRole('progressbar')).toHaveCount(0);
    await expect(page.getByLabel('Your solution: files chosen')).toContainText(
      'main.py',
    );
  }
  expect(state.submissions).toHaveLength(0);
});

const MB = 1024 * 1024;

const valueOf = (
  name: string,
  number: string,
  show: Schemas['RunValue']['show'],
): Schemas['RunValue'] => ({
  name,
  number,
  text: null,
  outcome: null,
  waiting: false,
  self_reported: false,
  show,
  facts: null,
  runs: null,
  values: null,
  error: null,
});

test('a row given in parts is one upload each, held to that part’s size', async ({
  page,
}, testInfo) => {
  const state = await stubApi(page, {
    inputs: [
      input({
        id: 'route',
        label: 'Route',
        max_size: 50 * MB,
        parts: [
          { title: 'Small grid', max_size: 10 * MB },
          { title: 'Big grid', max_size: 50 * MB },
        ],
      }),
    ],
  });
  await page.goto(PAGE);

  const form = page.getByRole('form', { name: 'Submit' });
  await expect(form.getByLabel('Small grid', { exact: true })).toBeAttached();
  await expect(form.getByLabel('Big grid', { exact: true })).toBeAttached();
  await expect(form.getByText('At most 50 MB.')).toBeVisible();

  const big = testInfo.outputPath('big.bin');
  await writeFile(big, Buffer.alloc(50 * MB + 1));
  await form.getByLabel('Big grid', { exact: true }).setInputFiles(big);
  await form.getByRole('button', { name: 'Submit' }).click();
  await expect(page.getByRole('alert')).toContainText('Too large: Route, Big grid');
  expect(state.slots).toHaveLength(0);

  await form.getByRole('button', { name: 'Remove big.bin' }).click();
  await form.getByLabel('Small grid', { exact: true }).setInputFiles({
    name: 'small.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('1\n'),
  });
  await form.getByRole('button', { name: 'Submit' }).click();
  await expect(page.getByText('Submitted as #1.')).toBeVisible();
  expect(
    state.slots.map((slot) => ({
      input: slot.input,
      filename: slot.filename,
      part: slot.part,
    })),
  ).toEqual([{ input: 'route', filename: 'small.txt', part: 1 }]);
  expect(state.submits[0]?.inputs).toEqual({
    route: {
      uploads: [],
      parts: {
        '1': { uploads: ['00000000-0000-4000-8000-000000000001'] },
      },
    },
  });
});

test('samples show now, and the rest appears when the task reveals', async ({
  page,
}) => {
  const samples: Schemas['Result'] = {
    ...queued,
    status: 'graded',
    compiled: 1,
    reveal_at: '2026-09-29T10:00:03Z',
    runs: [runOf({})],
    run_values: [valueOf('score', '10', 'always')],
    once: { reports: {}, outcomes: {}, texts: {} },
  };
  const revealed: Schemas['Result'] = {
    ...samples,
    reveal_at: null,
    runs: [runOf({}), runOf({ group: 'hidden', key: { grid: 'big.txt', seed: 2 } })],
    run_values: [
      valueOf('score', '10', 'always'),
      valueOf('full', '7', 'after_release'),
    ],
  };
  await stubApi(page, {
    later: revealed,
    submissions: [
      {
        number: 1,
        submitted_at: '2026-09-29T09:30:00Z',
        grading: samples,
      },
    ],
  });
  await page.goto(`${PAGE}?submission=1`);

  const detail = page.getByRole('region', { name: 'Submission 1' });
  await expect(detail.getByText('seed 1')).toBeVisible();
  await expect(detail.getByText('score')).toBeVisible();
  await expect(detail.getByText('big.txt · seed 2')).toHaveCount(0);
  await expect(detail.getByText('big.txt · seed 2')).toBeVisible({
    timeout: 15_000,
  });
  await expect(detail.getByText('full')).toBeVisible();
});

test('a result shows only what its show names, and a shown input downloads through its own route', async ({
  page,
}) => {
  const state = await stubApi(page, {
    runs: [
      {
        group: 'samples',
        place: 1,
        key: { input: { file: 'samples/1.in' } },
      },
    ],
    submissions: [
      {
        number: 1,
        submitted_at: '2026-09-29T09:30:00Z',
        grading: {
          ...graded,
          compiled: null,
          once: { reports: {}, outcomes: {}, texts: {} },
          inputs: { time_limit: 2, checker: { file: 'checker.py' } },
          runs: [runOf({ key: { input: { file: 'samples/1.in' } } })],
        },
      },
    ],
  });
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(PAGE);

  const shown = page.getByRole('region', { name: 'Group samples' }).first();
  await expect(shown).toContainText('Run 1');
  await expect(shown).toContainText('1.in');
  await page.getByRole('link', { name: '#1' }).click();
  const detail = page.getByRole('region', { name: 'Submission 1' });
  const samples = detail.getByRole('region', { name: 'Group samples' });
  await expect(samples).toContainText('1.in');
  await expect(samples.getByRole('columnheader')).toHaveText(['Run', 'Input']);
  await expect(detail.getByLabel('Inputs')).toContainText('time_limit2');
  await expect(detail.getByRole('button', { name: 'Show log' })).toHaveCount(0);

  await samples.getByRole('button', { name: 'Files of input, samples Run 1' }).click();
  await expect(samples.getByRole('link', { name: '1.in' })).toHaveAttribute(
    'href',
    '/-/downloads/acme/spring/sum/submissions/1/runs/samples/1/inputs/input',
  );
  await detail.getByRole('button', { name: 'Files of checker' }).click();
  await expect(detail.getByRole('link', { name: 'checker.py' })).toBeVisible();
  expect(state.filesAsked).toEqual([
    '/submissions/1/runs/samples/1/inputs/input',
    '/inputs/checker',
  ]);
  expect(await widthOf(page)).toBeLessThanOrEqual(375);
});

/** How wide the page is, which is no wider than the phone unless something sticks out. */
function widthOf(page: Page): Promise<number> {
  return page.locator('html').evaluate((el: { scrollWidth: number }) => el.scrollWidth);
}

test('on a phone a status and an outcome are read whole', async ({ page }) => {
  const at = '2026-09-29T09:30:00Z';
  await stubApi(page, {
    submissions: [
      { number: 1, submitted_at: at, grading: graded },
      { number: 2, submitted_at: at, grading: { ...queued, status: 'grading' } },
    ],
  });
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(`${PAGE}?submission=1`);

  const list = page.getByRole('table', { name: 'Your submissions' });
  const detail = page.getByRole('region', { name: 'Submission 1' });
  for (const word of [
    list.getByText('GRADED', { exact: true }),
    list.getByText('GRADING', { exact: true }),
    detail.getByText('wrong_answer').first(),
  ]) {
    await expect(word).toBeVisible();
    expect(
      await word.evaluate(
        (el: { scrollWidth: number; clientWidth: number }) =>
          el.scrollWidth - el.clientWidth,
      ),
    ).toBe(0);
  }
  expect(await widthOf(page)).toBeLessThanOrEqual(375);
});

test('on a phone a wide table in a statement scrolls, not the page', async ({
  page,
}) => {
  const cells = (text: string) => `| ${Array(8).fill(text).join(' | ')} |`;
  await stubApi(page, {
    statement: [cells('column'), cells('---'), cells('1000000000')].join('\n'),
  });
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto(PAGE);

  await expect(
    page.getByRole('columnheader', { name: 'column' }).last(),
  ).toBeAttached();
  expect(await widthOf(page)).toBeLessThanOrEqual(375);
  const last = page.getByRole('cell', { name: '1000000000' }).last();
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport({ ratio: 1 });
});

test('a submit made offline says so, and goes once the browser is online again', async ({
  page,
  context,
}) => {
  const state = await stubApi(page, {
    inputs: [input({ id: 'notes', type: 'text', label: 'Notes' })],
  });
  await page.goto(PAGE);
  await page.getByLabel('Notes').fill('my answer');
  await context.setOffline(true);
  await page.getByRole('button', { name: 'Submit' }).click();
  await expect(page.getByRole('alert')).toContainText('You are offline.');
  expect(state.submits).toHaveLength(0);

  await context.setOffline(false);
  await expect(page.getByText('Submitted as #1.')).toBeVisible();
  await expect(page.getByText('You are offline.')).toHaveCount(0);
  expect(state.submits).toHaveLength(1);
});
