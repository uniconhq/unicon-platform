import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { delay, http, HttpResponse, type RequestHandler } from 'msw';
import type {
  CheckFormula,
  DeclaredInput,
  Preparation,
  SaveRequest,
  TreeEntry,
  WorkflowForm,
  WorkflowItem,
} from '@/api/schema';
import { partTransfer } from '@/test/part-uploads';
import { renderApp } from '@/test/render';
import { CLASSIC, PRIMITIVES, versionOf, workflowItem } from '@/test/workflows';
import { afterAnswers, problem, server, signedIn, signedInAs } from '@/test/server';
import {
  TASK_API,
  CONTEST_API,
  draftTask,
  publicationList,
  publications,
  publishedTask,
  repoFiles,
  taskRequestOf,
  taskState,
  unchanged,
  fileContent,
  published,
  treeEntry,
} from '@/test/organiser';
import { declared, requestOf } from '@/test/task-values';
import {
  comeBackToTab,
  fakeLiveStream,
  nudge,
  openStream,
  realLiveStream,
} from '@/test/live';
import { specCatalogue } from '@/test/catalogue';
import { answerFor, formulaChecks } from '@/test/formulas';
import { nth } from '@/test/nth';
import { INPUTS_SHOWN_KEY } from '../../workflow/graph/inputs-shown';
import { uniconTokens } from '@/theme/theme';

/** The names of the files handed to the browser to save, in turn. */
const saved = vi.hoisted((): string[] => []);
vi.mock('@/lib/save-file', () => ({
  saveFile: (name: string) => {
    saved.push(name);
  },
}));

const TASK = `name: Shortest Path   # the title
workflow: unicon/checked@v1
inputs:
  submission: {contestant: {label: Your solution, max_size: 1MB}}
  language: {contestant: {options: [cpp, python], default: cpp}}
  checker: checker/checker.cpp
  time_limit: 2
  token: judge-token
submissions:
  max: 50
  rate: {count: 1, per: 30}
`;

/** The commit a listed file was last changed at, as the tree names it. */
const LISTED_AT = '9f8e7d6c5b4a39281706f5e4d3c2b1a098765432';

function file(path: string, size = 4, version: string | null = LISTED_AT): TreeEntry {
  return treeEntry({
    path,
    size,
    token: `token-${path}`,
    version,
    href:
      version === null
        ? null
        : `/-/downloads/acme/spring/sum/versions/${version}/${path}`,
  });
}

/** A workflow form whose workflow cannot be read. */
const UNREAD: WorkflowForm = {
  workflow: 'unicon/checked@v1',
  inputs: [],
  problem: 'The workflow unicon/checked@v1 cannot be read.',
  newer: null,
  yanked: null,
  text_values: [],
  value_words: {},
  limits: { max: 50, count: 1, per: 30 },
};

/** What unicon/checked@v1 declares, as the backend reads it. */
const CHECKED: WorkflowForm = {
  workflow: 'unicon/checked@v1',
  problem: null,
  newer: null,
  inputs: [
    declared('submission', 'file'),
    declared('language', 'enum', {
      options: [
        { id: 'cpp', name: 'C++' },
        { id: 'python', name: 'Python' },
        { id: 'java', name: 'Java' },
      ],
    }),
    declared('checker', 'file'),
    declared('time_limit', 'number', {
      title: 'Time limit',
      unit: 'seconds',
      help: 'The CPU time the program may use on each run.',
    }),
    declared('memory_limit', 'number', { optional: true }),
    declared('strict', 'boolean'),
    declared('greeting', 'text', { optional: true }),
    declared('token', 'text'),
  ],
  yanked: null,
  text_values: [],
  value_words: {},
  limits: { max: 50, count: 1, per: 30 },
};

/** unicon/checked's file, which reports the fraction its checker gives a run. */
const CHECKED_YAML = `inputs:
  submission: file
  language: {type: enum, options: [cpp, python, java]}
  checker: file
  time_limit: {type: number, title: Time limit, unit: seconds}
  memory_limit: {type: number, optional: true}
  strict: boolean
  greeting: {type: text, optional: true}
  token: text
steps: []
outputs:
  fraction: {from: "\${{ steps.check.fraction }}"}
  time_ms: {from: "\${{ steps.run.time_ms }}", unit: ms}
`;

/** A workflow like unicon/checked with no checker and no token. */
const TUNABLE_YAML = CHECKED_YAML.replace('  checker: file\n', '').replace(
  '  token: text\n',
  '',
);

/** What my-org/tunable declares, as the server answers it. */
const TUNABLE_INPUTS = CHECKED.inputs.filter(
  (input) => input.id !== 'checker' && input.id !== 'token',
);

const WORKFLOWS: WorkflowItem[] = [
  workflowItem({
    owner: 'unicon',
    name: 'checked',
    versions: ['v1', 'v3'],
    editable: false,
  }),
  workflowItem({ owner: 'my-org', name: 'tunable' }),
];

const PUBLISHED = published({ number: 4, grading_changed: true });

/**
 * The sum task with its request as above, read and saved whole, and its
 * workflow declaring what `form` says. Each save is kept in `sent`; with
 * `conflictWith`, the first is refused as a conflict and the request becomes
 * that text's, as if someone else had saved it.
 */
function taskBackend(
  options: {
    answer?: () => Response;
    conflictWith?: string;
    form?: WorkflowForm;
    contest?: string;
    /** The request as stored, in place of the one above. */
    content?: string;
    /** Each stored value's line, by name, where the server's is more than a plain leaf. */
    lines?: Record<string, string>;
    /** What the request's read waits for once a save went through. */
    readAfterSave?: Promise<void>;
    /**
     * Has each save prepare packages first, and says how that goes. As the
     * server does, the save writes its draft before it answers, and Unicon's
     * files again as it publishes once they are ready, so the request's token
     * moves twice.
     */
    preparing?: () => Preparation['status'] | null;
    /** The task's files with their tokens, which a save writes and checks. */
    files?: Map<string, string>;
  } = {},
) {
  const { form = UNREAD, preparing, files } = options;
  const {
    answer = () =>
      HttpResponse.json(
        preparing === undefined
          ? PUBLISHED
          : { preparation: `p${String(drafts)}`, version: 'draft' },
      ),
  } = options;

  let current = taskRequestOf(
    requestOf(options.content ?? TASK),
    'token-task',
    options.lines,
  );
  const sent: SaveRequest[] = [];
  /** The drafts written, and the last of them published. */
  let drafts = 0;
  let published = 0;
  /** The last save publishes as soon as its packages are ready, asked about or not. */
  const publish = () => {
    if (preparing?.() !== 'ready' || published === drafts) return;
    published = drafts;
    current = taskRequestOf(current.request, `token-published-${String(published)}`);
  };
  server.use(
    signedIn,
    taskState,
    publicationList,
    http.get(`${TASK_API}/preparation`, () => {
      publish();
      const status = preparing?.() ?? null;
      if (status === null) return HttpResponse.json(null);
      return HttpResponse.json({
        id: `p${String(drafts)}`,
        status,
        reason: status === 'refused' ? 'numpy has no such version' : null,
        errors: [],
        result: status === 'ready' ? PUBLISHED : null,
      });
    }),
    http.get(`${TASK_API}/files/:path`, ({ params }) => {
      const path = decodeURIComponent(String(params['path']));
      const token = files?.get(path);
      return token === undefined
        ? undefined
        : HttpResponse.json(
            fileContent({ path, content: 'int main() { return 0; }\n', token }),
          );
    }),
    http.get(`${TASK_API}/tree`, () => HttpResponse.json([])),
    http.get('/api/v1/blocks', () => HttpResponse.json(specCatalogue())),
    http.get(`${TASK_API}/request`, async () => {
      if (sent.length > 0) await options.readAfterSave;
      publish();
      return HttpResponse.json(current);
    }),
    http.get(`${TASK_API}/workflow-form`, () => HttpResponse.json(form)),
    http.get('/api/v1/workflows', () => HttpResponse.json(WORKFLOWS)),
    http.get('/api/v1/workflow-search', () =>
      HttpResponse.json({ items: WORKFLOWS, next: null }),
    ),
    http.get('/api/v1/workflows/:owner/:name/versions/:version', ({ params }) =>
      HttpResponse.json(
        params['name'] === 'tunable'
          ? versionOf(TUNABLE_YAML, TUNABLE_INPUTS)
          : versionOf(CHECKED_YAML, CHECKED.inputs),
      ),
    ),
    http.post(`${TASK_API}/save`, async ({ request }) => {
      const body = (await request.json()) as SaveRequest;
      publish();
      sent.push(body);
      if (options.conflictWith !== undefined && sent.length === 1) {
        current = taskRequestOf(requestOf(options.conflictWith), 'token-theirs');
        return problem(409, 'conflict');
      }
      const change = body.request ?? null;
      // A save made with the token of a request since saved over is refused.
      if (change !== null && change.token !== current.token) {
        return problem(409, 'conflict');
      }
      if (
        files !== undefined &&
        body.changes.some(({ path, token }) => (files.get(path) ?? null) !== token)
      ) {
        return problem(409, 'conflict');
      }
      drafts += 1;
      const answered = answer();
      // A refused save, such as one asking to confirm, writes nothing.
      if (change !== null && answered.ok) {
        current = taskRequestOf(change.request, `token-${String(sent.length)}`);
      }
      if (files !== undefined && answered.ok) {
        for (const { path, remove } of body.changes) {
          if (remove) files.delete(path);
          else files.set(path, `token-${path}-${String(sent.length)}`);
        }
      }
      return answered;
    }),
    ...repoFiles,
  );
  const { contest } = options;
  if (contest !== undefined) {
    server.use(
      http.get(`${CONTEST_API}/files/:path`, () =>
        HttpResponse.json(
          fileContent({
            path: 'contest.yaml',
            content: contest,
            token: 'token-contest',
          }),
        ),
      ),
    );
  }
  /** Someone else saving the task. */
  const elsewhere = (content: string) => {
    current = taskRequestOf(requestOf(content), 'token-theirs');
  };
  return { sent, elsewhere };
}

function asManager() {
  server.use(...signedInAs('manager', { task: publishedTask }));
}

function fill(field: HTMLElement, value: string) {
  fireEvent.change(field, { target: { value } });
}

/** A field inside one box of a card, found by the box's name. */
function fieldIn(
  scope: HTMLElement,
  box: string | RegExp,
  name: string | RegExp,
): HTMLElement {
  return within(within(scope).getByRole('group', { name: box })).getByLabelText(name);
}

function written(body: SaveRequest | undefined): Record<string, unknown> {
  return body?.request?.request ?? {};
}

async function openTask() {
  renderApp('/orgs/acme/contests/spring/tasks/sum');
  const inputs = await screen.findByRole('region', { name: 'Inputs' });
  const submissions = screen.getByRole('region', { name: 'Submissions' });
  const workflow = screen.getByRole('region', { name: 'Workflow' });
  return { inputs, submissions, workflow };
}

/** The task opened by its manager, its checker stored as checker/checker.cpp. */
async function openWithChecker(
  form: WorkflowForm,
  {
    handlers = [],
    preparing,
  }: {
    handlers?: RequestHandler[];
    preparing?: () => Preparation['status'] | null;
  } = {},
) {
  const backend = taskBackend({
    form,
    files: new Map([['checker/checker.cpp', 'token-checker']]),
    ...(preparing === undefined ? {} : { preparing }),
  });
  asManager();
  server.use(
    http.get(`${TASK_API}/tree`, ({ request }) =>
      new URL(request.url).searchParams.get('path') === 'checker'
        ? HttpResponse.json([file('checker/checker.cpp', 21)])
        : undefined,
    ),
    ...handlers,
  );
  const opened = await openTask();
  const checker = within(opened.inputs).getByRole('group', { name: 'checker' });
  return { ...backend, ...opened, checker };
}

/** Save, once an edited formula's line has the server's check its tree comes from. */
async function save() {
  const bar = await screen.findByRole('region', { name: 'Save the task' });
  await waitFor(() => expect(within(bar).queryByText('Checking formulas…')).toBeNull());
  await userEvent.click(within(bar).getByRole('button', { name: 'Save' }));
  return bar;
}

/**
 * Each test drives the whole task page, its cards built from many reads,
 * which takes jsdom far longer than a browser, more so with the rest of the
 * suite running beside it.
 */
describe('the cards that build a task', { timeout: 30_000 }, () => {
  it('asks before leaving with changes not saved, and leaves at once after the save', async () => {
    taskBackend({ form: CHECKED });
    const page = '/orgs/acme/contests/spring/tasks/sum';
    const away = '/orgs/acme/contests/spring';
    const { router } = renderApp(page);
    const inputs = await screen.findByRole('region', { name: 'Inputs' });

    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    await act(() => router.navigate(away));
    const asking = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    expect(asking).toHaveTextContent('Your changes to the task are not saved.');
    await userEvent.click(within(asking).getByRole('button', { name: 'Stay' }));
    expect(router.state.location.pathname).toBe(page);

    await save();
    await screen.findByText('Saved and published as publication 4.');
    await act(() => router.navigate(away));
    await waitFor(() => expect(router.state.location.pathname).toBe(away));
    expect(screen.queryByRole('dialog', { name: 'Leave without saving?' })).toBeNull();
  });

  it('names each input’s type in words, as the workflow editor does', async () => {
    taskBackend({ form: CHECKED });
    const { inputs } = await openTask();
    const typeOf = (name: string) =>
      within(within(inputs).getByRole('group', { name })).getByText(
        /^(File|Selection|Number|Boolean|Text)$/,
      ).textContent;
    expect(typeOf('submission')).toBe('File');
    expect(typeOf('language')).toBe('Selection');
    expect(typeOf('Time limit (seconds)')).toBe('Number');
    expect(typeOf('strict')).toBe('Boolean');
    expect(typeOf('greeting')).toBe('Text');
    expect(within(inputs).queryByText(/^(enum|boolean)$/)).toBeNull();
  });

  it('keeps a choice or a number on the inputs card as wide as it needs, not the card', async () => {
    taskBackend({ form: CHECKED });
    const { inputs } = await openTask();
    for (const field of [
      fieldIn(inputs, 'language', 'Who gives it'),
      fieldIn(inputs, 'Time limit (seconds)', /^Time limit/),
      fieldIn(inputs, 'strict', 'strict'),
    ]) {
      expect(field.closest('[class*="narrow"]')).not.toBeNull();
    }
  });

  it('builds the inputs from the workflow, each by its title, and saves what changed in one save', async () => {
    const { sent } = taskBackend({ form: CHECKED });
    asManager();
    const { inputs, submissions } = await openTask();

    expect(within(submissions).getByLabelText('Most submissions')).toBeDisabled();
    expect(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/)).toHaveValue('2');
    expect(
      within(inputs).getByRole('button', { name: 'About Time limit (seconds)' }),
    ).toBeVisible();
    expect(fieldIn(inputs, 'submission', 'Who gives it')).toHaveValue('contestant');
    expect(fieldIn(inputs, 'Time limit (seconds)', 'Who gives it')).toHaveValue(
      'setting',
    );

    fill(fieldIn(inputs, 'submission', 'Label shown to contestants'), 'Your program');
    fireEvent.click(
      within(within(inputs).getByRole('group', { name: 'language' })).getByRole(
        'checkbox',
        { name: 'Java' },
      ),
    );
    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    fill(fieldIn(inputs, 'memory_limit', 'memory_limit'), '256');
    fill(fieldIn(inputs, 'strict', 'strict'), 'true');
    fill(fieldIn(inputs, 'greeting', 'greeting'), '42');
    expect(fieldIn(inputs, 'token', 'token')).toHaveValue('judge-token');

    const bar = await screen.findByRole('region', { name: 'Save the task' });
    expect(within(bar).getByRole('list', { name: 'What changed' })).toHaveTextContent(
      'Inputs: Time limit (seconds)',
    );
    await save();

    expect(
      await screen.findByText('Saved and published as publication 4.'),
    ).toBeVisible();
    expect(sent).toHaveLength(1);
    expect(sent[0]?.request?.token).toBe('token-task');
    expect(written(sent[0])['inputs']).toEqual({
      submission: { contestant: { label: 'Your program', max_size: '1MB' } },
      language: { contestant: { options: ['cpp', 'python', 'java'], default: 'cpp' } },
      checker: 'checker/checker.cpp',
      time_limit: 3,
      token: 'judge-token',
      memory_limit: 256,
      strict: true,
      greeting: '42',
    });
    expect(written(sent[0])['name']).toBe('Shortest Path');
  });

  it('shows, as an empty label’s placeholder, what contestants then see', async () => {
    taskBackend({
      form: {
        ...CHECKED,
        inputs: [
          declared('submission', 'file', { title: 'Solution' }),
          ...CHECKED.inputs.slice(1),
        ],
      },
    });
    const { inputs } = await openTask();

    // An empty label shows contestants the workflow's title, and its key only
    // where it gives none.
    expect(fieldIn(inputs, 'Solution', 'Label shown to contestants')).toHaveAttribute(
      'placeholder',
      'Solution',
    );
    expect(fieldIn(inputs, 'language', 'Label shown to contestants')).toHaveAttribute(
      'placeholder',
      'language',
    );
  });

  it('shows a contestant input’s help behind an ⓘ, and no input’s key beside its title', async () => {
    taskBackend({
      form: {
        ...CHECKED,
        inputs: [
          declared('submission', 'file', {
            title: 'Solution',
            help: 'The source file the contestant submits.',
          }),
          ...CHECKED.inputs.slice(1),
        ],
      },
    });
    const user = userEvent.setup();
    const { inputs } = await openTask();

    const solution = within(inputs).getByRole('group', { name: 'Solution' });
    await user.click(within(solution).getByRole('button', { name: 'About Solution' }));
    expect(
      await screen.findByText('The source file the contestant submits.'),
    ).toBeVisible();
    expect(within(solution).queryByText('submission')).toBeNull();
    // An input the workflow gives no title keeps its key as its title, and no ⓘ.
    const language = within(inputs).getByRole('group', { name: 'language' });
    expect(within(language).getByRole('heading', { name: 'language' })).toBeVisible();
    expect(within(language).queryByRole('button', { name: /^About/ })).toBeNull();
    expect(within(inputs).queryByText('time_limit')).toBeNull();
    expect(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/)).toBeVisible();
  });

  it('views and replaces a setting’s file in its box, saving the new one with the task and taking out the old', async () => {
    const { sent, checker } = await openWithChecker(CHECKED);
    const user = userEvent.setup();

    expect(await within(checker).findByText('checker.cpp, 21 B')).toBeVisible();
    expect(within(checker).queryByRole('textbox')).toBeNull();
    await user.click(within(checker).getByRole('button', { name: 'View checker' }));
    expect(
      await within(checker).findByLabelText('What checker.cpp holds'),
    ).toHaveTextContent('int main() { return 0; }');

    await user.click(within(checker).getByRole('button', { name: 'Replace checker' }));
    await user.upload(
      within(checker).getByLabelText('checker: a new file'),
      new File(['print(1)\n'], 'checker.py'),
    );
    expect(await within(checker).findByText('checker.py, 9 B')).toBeVisible();
    // Waiting for the save, marked as a replaced file of a run is.
    expect(within(checker).getByText('Replaced')).toBeVisible();
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    // One change, said once.
    expect(
      within(within(bar).getByRole('list', { name: 'What changed' }))
        .getAllByRole('listitem')
        .map((item) => item.textContent)
        .filter((line) => line.startsWith('Inputs:')),
    ).toEqual(['Inputs: checker, a new file']);
    await save();

    const body = await waitForSave(sent);
    expect(written(body)['inputs']).toMatchObject({ checker: 'checker/checker.py' });
    expect(body.changes.filter((change) => change.path.startsWith('checker'))).toEqual([
      {
        path: 'checker/checker.py',
        token: null,
        content: btoa('print(1)\n'),
        encoding: 'base64',
        remove: false,
      },
      {
        path: 'checker/checker.cpp',
        token: 'token-checker',
        remove: true,
        encoding: 'utf-8',
      },
    ]);
  });

  it('sends a file once: after a save of files alone, the next edit sends no file', async () => {
    const { sent, checker, inputs } = await openWithChecker(CHECKED);
    const user = userEvent.setup();

    await within(checker).findByText('checker.cpp, 21 B');
    await user.click(within(checker).getByRole('button', { name: 'Replace checker' }));
    await user.upload(
      within(checker).getByLabelText('checker: a new file'),
      new File(['int main() { return 1; }\n'], 'checker.cpp'),
    );
    await within(checker).findByText('checker.cpp, 25 B');
    await save();
    const first = await waitForSave(sent);
    expect(first.request).toBeUndefined();
    expect(first.changes.map((change) => change.path)).toEqual(['checker/checker.cpp']);
    expect(
      await screen.findByText('Saved and published as publication 4.'),
    ).toBeVisible();
    await waitFor(() =>
      expect(screen.getByRole('region', { name: 'Save the task' })).toHaveClass(
        /saveSettled/,
      ),
    );
    expect(within(checker).queryByText('Replaced')).toBeNull();

    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    await save();
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]?.changes).toEqual([]);
  });

  it('keeps a file waiting for the save when the draft is published as it is', async () => {
    let answers = 0;
    const { sent } = taskBackend({
      form: CHECKED,
      answer: () => {
        answers += 1;
        return answers === 1
          ? problem(503, 'unavailable')
          : HttpResponse.json(PUBLISHED);
      },
    });
    server.use(
      ...signedInAs('manager', { task: { ...publishedTask, draft: true } }),
      http.get(`${TASK_API}/tree`, ({ request }) =>
        new URL(request.url).searchParams.get('path') === 'checker'
          ? HttpResponse.json([file('checker/checker.cpp', 21)])
          : undefined,
      ),
      http.get(`${TASK_API}/files/:path`, ({ params }) =>
        decodeURIComponent(String(params['path'])) === 'checker/checker.cpp'
          ? HttpResponse.json(
              fileContent({
                path: 'checker/checker.cpp',
                content: 'int main() { return 0; }\n',
                token: 'token-checker',
              }),
            )
          : undefined,
      ),
    );
    const { inputs } = await openTask();
    const checker = within(inputs).getByRole('group', { name: 'checker' });
    const user = userEvent.setup();

    await within(checker).findByText('checker.cpp, 21 B');
    await user.click(within(checker).getByRole('button', { name: 'Replace checker' }));
    await user.upload(
      within(checker).getByLabelText('checker: a new file'),
      new File(['print(1)\n'], 'checker.py'),
    );
    await within(checker).findByText('checker.py, 9 B');
    // The cards' save is refused, so the file still waits.
    await save();
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(await within(checker).findByText('Replaced')).toBeVisible();

    const status = screen.getByLabelText('Where the task stands');
    await user.click(within(status).getByRole('button', { name: 'Publish it' }));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]?.changes).toEqual([]);
    expect(
      await screen.findByText('Saved and published as publication 4.'),
    ).toBeVisible();
    expect(within(checker).getByText('checker.py, 9 B')).toBeVisible();
    expect(within(checker).getByText('Replaced')).toBeVisible();

    await save();
    await waitFor(() => expect(sent).toHaveLength(3));
    expect(sent[2]?.changes.map((change) => change.path)).toEqual([
      'checker/checker.py',
      'checker/checker.cpp',
    ]);
  });

  it('puts a setting’s file back as it was on Undo', async () => {
    const { checker } = await openWithChecker(CHECKED);
    const user = userEvent.setup();

    await within(checker).findByText('checker.cpp, 21 B');
    await user.click(within(checker).getByRole('button', { name: 'Replace checker' }));
    await user.upload(
      within(checker).getByLabelText('checker: a new file'),
      new File(['x'], 'other.cpp'),
    );
    await user.click(
      await within(checker).findByRole('button', {
        name: 'Undo the new file of checker',
      }),
    );
    expect(await within(checker).findByText('checker.cpp, 21 B')).toBeVisible();
    await waitFor(() =>
      expect(screen.queryByRole('list', { name: 'What changed' })).toBeNull(),
    );
  });

  it('offers an upload the door holds for a setting in its box, staging it for the save rather than saving', async () => {
    const { sent, checker } = await openWithChecker(CHECKED, {
      handlers: [
        http.get(`${TASK_API}/organise/part-uploads`, () =>
          HttpResponse.json([
            {
              ...partTransfer('up-checker', 'stored'),
              path: 'big.bin',
              size: 300 * 1024,
            },
            // Not one the checker's box would write, nor one that has arrived whole.
            { ...partTransfer('up-tests', 'stored'), path: 'tests/big.bin' },
            { ...partTransfer('up-open', 'open'), path: 'open.bin' },
          ]),
        ),
      ],
    });
    const user = userEvent.setup();

    await within(checker).findByText('checker.cpp, 21 B');
    const offered = await within(checker).findByRole('button', {
      name: 'Use uploaded: big.bin, 300 KB, for checker',
    });
    expect(within(checker).getAllByRole('button', { name: /^Use uploaded/ })).toEqual([
      offered,
    ]);
    await user.click(offered);
    expect(await within(checker).findByText('big.bin, 300 KB')).toBeVisible();
    expect(within(checker).getByText('Replaced')).toBeVisible();
    expect(within(checker).queryByRole('button', { name: /^Use uploaded/ })).toBeNull();
    // Staged, not saved: the save bar holds it until Save.
    expect(sent).toHaveLength(0);

    // Undo clears it, and the upload is offered again.
    await user.click(
      within(checker).getByRole('button', { name: 'Undo the new file of checker' }),
    );
    expect(await within(checker).findByText('checker.cpp, 21 B')).toBeVisible();
    await user.click(
      await within(checker).findByRole('button', {
        name: 'Use uploaded: big.bin, 300 KB, for checker',
      }),
    );
    await within(checker).findByText('big.bin, 300 KB');
    expect(sent).toHaveLength(0);
    await save();

    const body = await waitForSave(sent);
    expect(written(body)['inputs']).toMatchObject({ checker: 'big.bin' });
    // Written by the upload's id, so nothing is sent again.
    expect(body.changes).toEqual([
      {
        path: 'big.bin',
        token: null,
        upload: 'up-checker',
        encoding: 'utf-8',
        remove: false,
      },
      {
        path: 'checker/checker.cpp',
        token: 'token-checker',
        remove: true,
        encoding: 'utf-8',
      },
    ]);
  });

  describe('a file chosen for a setting, through a change of workflow', () => {
    /** The checker replaced by checker.py, waiting for the save. */
    async function replaceChecker(form: WorkflowForm) {
      const opened = await openWithChecker(form);
      const { checker } = opened;
      const user = userEvent.setup();
      await within(checker).findByText('checker.cpp, 21 B');
      await user.click(
        within(checker).getByRole('button', { name: 'Replace checker' }),
      );
      await user.upload(
        within(checker).getByLabelText('checker: a new file'),
        new File(['print(1)\n'], 'checker.py'),
      );
      await within(checker).findByText('checker.py, 9 B');
      return opened;
    }

    it('stays, the setting naming it, when the new version still takes that input as a file', async () => {
      const { sent, workflow } = await replaceChecker({
        ...CHECKED,
        newer: 'v3',
      });

      await userEvent.click(
        within(
          within(workflow).getByRole('status', { name: 'A newer version' }),
        ).getByRole('button', { name: 'Use v3' }),
      );

      // The card is drawn again from the new version once it is read.
      const checker = () =>
        within(
          within(screen.getByRole('region', { name: 'Inputs' })).getByRole('group', {
            name: 'checker',
          }),
        );
      await waitFor(() =>
        expect(
          within(workflow).getByText('unicon/checked@v3', { exact: true }),
        ).toBeVisible(),
      );
      await waitFor(() => expect(checker().getByText('checker.py, 9 B')).toBeVisible());
      expect(checker().getByText('Replaced')).toBeVisible();
      await save();
      const body = await waitForSave(sent);
      expect(written(body)['workflow']).toBe('unicon/checked@v3');
      expect(written(body)['inputs']).toMatchObject({ checker: 'checker/checker.py' });
      expect(
        body.changes
          .filter((change) => change.path.startsWith('checker'))
          .map((change) => change.path),
      ).toEqual(['checker/checker.py', 'checker/checker.cpp']);
    });

    it('goes with the input when the new version does not have it', async () => {
      const { sent, workflow } = await replaceChecker({ ...CHECKED, newer: 'v3' });
      server.use(
        http.get('/api/v1/workflows/:owner/:name/versions/:version', ({ params }) =>
          params['version'] === 'v3'
            ? HttpResponse.json(
                versionOf(CHECKED_YAML.replace('  checker: file\n', '')),
              )
            : undefined,
        ),
      );

      await userEvent.click(
        within(
          within(workflow).getByRole('status', { name: 'A newer version' }),
        ).getByRole('button', { name: 'Use v3' }),
      );

      const bar = await screen.findByRole('region', { name: 'Save the task' });
      await waitFor(() =>
        expect(
          within(bar).getByRole('list', { name: 'What changed' }),
        ).not.toHaveTextContent('a new file'),
      );
      await save();
      const body = await waitForSave(sent);
      expect(
        body.changes.filter((change) => change.path.startsWith('checker')),
      ).toEqual([]);
    });
  });

  it('says a newer version of the workflow is out and takes it only when asked', async () => {
    const { sent } = taskBackend({ form: { ...CHECKED, newer: 'v3' } });
    asManager();
    const { workflow } = await openTask();

    const notice = within(workflow).getByRole('status', { name: 'A newer version' });
    expect(notice).toHaveTextContent('v3 available');
    expect(notice).toHaveTextContent(
      'The task grades with unicon/checked@v1 until unicon/checked@v3 is chosen and saved.',
    );
    expect(
      within(workflow).getByRole('link', { name: 'Open unicon/checked@v1' }),
    ).toBeVisible();
    await userEvent.click(within(notice).getByRole('button', { name: 'Use v3' }));

    expect(
      within(workflow).getByText('unicon/checked@v3', { exact: true }),
    ).toBeVisible();
    expect(sent).toEqual([]);
    await save();
    expect(written(await waitForSave(sent))['workflow']).toBe('unicon/checked@v3');
  });

  it('shows the inputs the workflow’s steps read behind the editor’s switch, hidden at first', async () => {
    taskBackend({ form: CHECKED });
    server.use(
      http.get('/api/v1/primitives', () => HttpResponse.json(PRIMITIVES)),
      http.get('/api/v1/workflows/:owner/:name/versions/:version', () =>
        HttpResponse.json(versionOf(CLASSIC)),
      ),
    );
    asManager();
    const { workflow } = await openTask();

    expect(
      await within(workflow).findByRole('group', { name: 'Step run' }),
    ).toBeVisible();
    expect(
      within(workflow).queryByRole('group', { name: 'Input submission' }),
    ).toBeNull();
    await userEvent.click(
      within(workflow).getByRole('checkbox', { name: 'Show inputs and files' }),
    );

    expect(
      within(workflow).getByRole('group', { name: 'Input submission' }),
    ).toBeVisible();
    expect(localStorage.getItem(INPUTS_SHOWN_KEY)).toBe('shown');
  });

  it('opens a box of the workflow in the drawer its own page opens, nothing to change', async () => {
    taskBackend({ form: CHECKED });
    server.use(
      http.get('/api/v1/primitives', () => HttpResponse.json(PRIMITIVES)),
      http.get('/api/v1/workflows/:owner/:name/versions/:version', () =>
        HttpResponse.json(versionOf(CLASSIC)),
      ),
    );
    asManager();
    const { workflow } = await openTask();

    const run = await within(workflow).findByRole('group', { name: 'Step run' });
    await userEvent.click(within(run).getByRole('button', { name: /^run/ }));
    const drawer = await screen.findByRole('complementary', { name: 'Step run' });
    expect(within(drawer).getByRole('textbox', { name: 'Key' })).toBeDisabled();
    expect(within(drawer).queryByRole('button', { name: /^Remove/ })).toBeNull();
  });

  it('lists another’s public workflow the list leaves out, with its versions', async () => {
    taskBackend({
      form: CHECKED,
      content: TASK.replace('unicon/checked@v1', 'judgekit/special@v1'),
    });
    server.use(
      http.get('/api/v1/workflows/judgekit/special', () =>
        HttpResponse.json(
          workflowItem({
            owner: 'judgekit',
            name: 'special',
            versions: ['v1', 'v2'],
            editable: false,
          }),
        ),
      ),
    );
    asManager();
    const { workflow } = await openTask();

    expect(
      await within(workflow).findByText('judgekit/special@v1', { exact: true }),
    ).toBeVisible();
    expect(
      await within(workflow).findByRole('button', { name: 'Choose a workflow' }),
    ).toBeEnabled();
  });

  it('says the organiser cannot see a workflow they may not read', async () => {
    taskBackend({
      form: CHECKED,
      content: TASK.replace('unicon/checked@v1', 'someone/hidden@v1'),
    });
    server.use(
      http.get('/api/v1/workflows/someone/hidden', () => problem(404, 'not_found')),
    );
    asManager();
    const { workflow } = await openTask();

    expect(
      await within(workflow).findByText('This workflow could not be read.'),
    ).toBeVisible();
    expect(
      within(workflow).getByText('someone/hidden@v1', { exact: true }),
    ).toBeVisible();
  });

  it('shows the inputs of another workflow as soon as it is chosen, and drops those it does not have', async () => {
    const { sent } = taskBackend({ form: CHECKED });
    asManager();
    const { inputs, workflow } = await openTask();

    expect(within(inputs).getByRole('group', { name: 'checker' })).toBeVisible();
    await userEvent.click(
      await within(workflow).findByRole('button', { name: 'Choose a workflow' }),
    );
    await userEvent.click(
      await screen.findByRole('button', { name: 'Choose my-org/tunable' }),
    );
    await waitFor(() =>
      expect(within(inputs).queryByRole('group', { name: 'checker' })).toBeNull(),
    );
    expect(within(inputs).queryByRole('group', { name: 'token' })).toBeNull();
    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '4');
    await save();

    const saved = written(await waitForSave(sent));
    expect(saved['workflow']).toBe('my-org/tunable@v1');
    expect(saved['inputs']).toEqual({
      submission: { contestant: { label: 'Your solution', max_size: '1MB' } },
      language: { contestant: { options: ['cpp', 'python'], default: 'cpp' } },
      time_limit: 4,
    });
  });

  it('drops a run column another workflow chosen does not have, keeping its rows', async () => {
    const { sent } = taskBackend({
      form: CHECKED,
      content: `name: Sum
workflow: unicon/checked@v1
inputs:
  submission: contestant
  time_limit: 2
runs:
  - {checker: checker/a.cpp, greeting: hi}
  - {checker: checker/b.cpp, greeting: yo}
`,
    });
    asManager();
    const { workflow } = await openTask();
    const runs = screen.getByRole('region', { name: 'Runs' });
    expect(within(runs).getByRole('columnheader', { name: /checker/i })).toBeVisible();

    await userEvent.click(
      await within(workflow).findByRole('button', { name: 'Choose a workflow' }),
    );
    await userEvent.click(
      await screen.findByRole('button', { name: 'Choose my-org/tunable' }),
    );
    await waitFor(() =>
      expect(within(runs).queryByRole('columnheader', { name: /checker/i })).toBeNull(),
    );
    await save();

    expect(written(await waitForSave(sent))['runs']).toEqual([
      { greeting: 'hi' },
      { greeting: 'yo' },
    ]);
  });

  it('offers to remove a run column the workflow does not have, and saves without it', async () => {
    const { sent } = taskBackend({
      form: CHECKED,
      content: `name: Sum
workflow: unicon/checked@v1
inputs:
  submission: contestant
  time_limit: 2
runs:
  - {input: tests/1.in, answer: tests/1.ans, greeting: hi}
`,
    });
    asManager();
    await openTask();
    const runs = screen.getByRole('region', { name: 'Runs' });
    expect(runs).toHaveTextContent('Not an input of the workflow');

    await userEvent.click(within(runs).getByRole('button', { name: 'Remove input' }));
    await userEvent.click(within(runs).getByRole('button', { name: 'Remove answer' }));
    expect(within(runs).queryByRole('button', { name: /^Remove (?!row )/ })).toBeNull();
    await save();

    expect(written(await waitForSave(sent))['runs']).toEqual([{ greeting: 'hi' }]);
  });

  it('removes an input’s key when its value is cleared, and one the workflow does not have', async () => {
    const { sent } = taskBackend({
      form: {
        ...CHECKED,
        inputs: CHECKED.inputs.filter((input) => input.id !== 'token'),
      },
    });
    asManager();
    const { inputs } = await openTask();

    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '');
    const unused = within(inputs).getByRole('region', {
      name: 'Not used by this workflow',
    });
    await userEvent.click(within(unused).getByRole('button', { name: 'Remove token' }));
    fill(fieldIn(inputs, 'submission', 'Label shown to contestants'), '');
    fill(fieldIn(inputs, 'submission', 'Maximum size'), '');
    await save();

    const saved = written(await waitForSave(sent)) as {
      inputs: Record<string, unknown>;
    };
    // A contestant input with nothing set for contestants is the contestant's
    // alone.
    expect(saved.inputs).toEqual({
      submission: 'contestant',
      language: { contestant: { options: ['cpp', 'python'], default: 'cpp' } },
      checker: 'checker/checker.cpp',
    });
  });

  it('asks for a workflow, with why, when the saved one cannot be read, and saves the inputs as they are', async () => {
    const { sent } = taskBackend();
    const { inputs, submissions } = await openTask();

    expect(within(inputs).getByText('Choose a workflow.')).toBeVisible();
    expect(
      within(inputs).getByText('The workflow unicon/checked@v1 cannot be read.'),
    ).toBeVisible();
    expect(within(inputs).queryAllByRole('textbox')).toHaveLength(0);
    expect(within(inputs).queryAllByRole('group')).toHaveLength(0);

    fill(within(submissions).getByLabelText('Most submissions'), '20');
    await save();
    expect(written(await waitForSave(sent))['inputs']).toEqual({
      submission: { contestant: { label: 'Your solution', max_size: '1MB' } },
      language: { contestant: { options: ['cpp', 'python'], default: 'cpp' } },
      checker: 'checker/checker.cpp',
      time_limit: 2,
      token: 'judge-token',
    });
  });

  it('keeps the stored inputs and runs when the saved workflow that cannot be read is chosen again', async () => {
    const { sent } = taskBackend({
      content: `name: Sum
workflow: unicon/checked@v1
inputs:
  submission: contestant
  checker: checker/checker.cpp
  time_limit: 2
  token: judge-token
runs:
  - {answer: tests/1.ans, greeting: hi}
`,
    });
    const { inputs, submissions, workflow } = await openTask();
    const runs = screen.getByRole('region', { name: 'Runs' });

    await userEvent.click(
      await within(workflow).findByRole('button', { name: 'Choose a workflow' }),
    );
    await userEvent.click(
      await screen.findByRole('button', { name: 'Choose my-org/tunable' }),
    );
    expect(
      await within(inputs).findByRole('group', { name: 'Time limit (seconds)' }),
    ).toBeVisible();
    expect(within(inputs).queryByRole('group', { name: 'checker' })).toBeNull();
    await waitFor(() =>
      expect(within(runs).queryByRole('columnheader', { name: /answer/i })).toBeNull(),
    );

    await userEvent.click(
      within(workflow).getByRole('button', { name: 'Choose a workflow' }),
    );
    await userEvent.selectOptions(
      await screen.findByRole('combobox', { name: 'Version of unicon/checked' }),
      'v1',
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Choose unicon/checked' }),
    );
    expect(await within(inputs).findByText('Choose a workflow.')).toBeVisible();

    fill(within(submissions).getByLabelText('Most submissions'), '20');
    await save();
    const saved = written(await waitForSave(sent));
    expect(saved['workflow']).toBe('unicon/checked@v1');
    expect(saved['inputs']).toEqual({
      submission: 'contestant',
      checker: 'checker/checker.cpp',
      time_limit: 2,
      token: 'judge-token',
    });
    expect(saved['runs']).toEqual([{ answer: 'tests/1.ans', greeting: 'hi' }]);
  });

  it('asks for a workflow, with why, when the task names none, and shows its inputs once one is chosen', async () => {
    taskBackend({
      content: 'name: Sum\n',
      form: {
        ...UNREAD,
        workflow: null,
        problem: 'The task does not name a workflow yet. Choose one.',
      },
    });
    asManager();
    const { inputs, workflow } = await openTask();

    expect(within(inputs).getByText('Choose a workflow.')).toBeVisible();
    expect(
      within(inputs).getByText('The task does not name a workflow yet. Choose one.'),
    ).toBeVisible();
    expect(within(inputs).queryAllByRole('textbox')).toHaveLength(0);

    await userEvent.click(
      await within(workflow).findByRole('button', { name: 'Choose a workflow' }),
    );
    await userEvent.click(
      await screen.findByRole('button', { name: 'Choose my-org/tunable' }),
    );
    expect(
      await within(inputs).findByRole('group', { name: 'Time limit (seconds)' }),
    ).toBeVisible();
    expect(within(inputs).queryByText('Choose a workflow.')).toBeNull();
  });

  it('keeps an observer’s fields readable, hides changes, and links the role chip to task organisers', async () => {
    taskBackend({ form: CHECKED });
    server.use(...signedInAs('observer', { task: publishedTask }));
    const { inputs } = await openTask();
    expect(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/)).toBeDisabled();
    const scoring = screen.getByRole('region', { name: 'Scoring' });
    expect(within(scoring).getByText('Read only')).toBeVisible();
    expect(within(scoring).queryByRole('button', { name: 'Add a value' })).toBeNull();
    const checks = screen.getByRole('region', { name: 'Checks' });
    expect(within(checks).queryByRole('button', { name: 'Add a check' })).toBeNull();
    await userEvent.click(
      within(scoring).getByRole('button', { name: 'About Read only' }),
    );
    expect(
      within(screen.getByText(/Your role here/)).getByRole('link', {
        name: 'Task organisers',
      }),
    ).toHaveAttribute('href', '/orgs/acme/contests/spring/tasks/sum/organisers');
  });

  it('lets an admin change the submission rules, and names a draft’s problems where they are fixed', async () => {
    const { sent } = taskBackend({
      answer: () =>
        HttpResponse.json({ version: '5e6f', errors: draftTask.errors, held_back: [] }),
    });
    const { submissions } = await openTask();

    fill(within(submissions).getByLabelText('Most submissions'), '20');
    fill(within(submissions).getByLabelText('Submissions in a window'), '2');
    fill(within(submissions).getByLabelText('Length of the window (seconds)'), '60');
    await save();

    const outcome = (await screen.findByText(/Saved as a draft/))
      .parentElement as HTMLElement;
    expect(within(outcome).getByRole('list', { name: 'Errors' })).toHaveTextContent(
      'Inputs: setter: There is no file under data/hidden/ in the task.',
    );
    expect(written(sent[0])['submissions']).toEqual({
      max: 20,
      rate: { count: 2, per: 60 },
    });
  });

  it('sends a number field the page cannot read as a number, and shows the server’s word on it from the draft', async () => {
    const { sent } = taskBackend({
      answer: () =>
        HttpResponse.json({
          version: '5e6f',
          errors: [
            {
              path: ['submissions', 'max'],
              message: 'Give a whole number, such as 20.',
            },
          ],
          held_back: [],
        }),
    });
    const { submissions } = await openTask();

    fill(within(submissions).getByLabelText('Most submissions'), 'lots');
    const bar = screen.getByRole('region', { name: 'Save the task' });
    expect(bar).not.toHaveTextContent('Fix before saving');
    await save();

    const outcome = (await screen.findByText(/Saved as a draft/))
      .parentElement as HTMLElement;
    expect(within(outcome).getByRole('list', { name: 'Errors' })).toHaveTextContent(
      'Give a whole number, such as 20.',
    );
    expect(written(sent[0])['submissions']).toMatchObject({ max: 'lots' });
  });

  it('saves the least cores and disk a machine grading the task has', async () => {
    const { sent } = taskBackend();
    await openTask();
    const machines = screen.getByRole('region', { name: 'Machines' });

    fill(within(machines).getByLabelText('Cores'), '4');
    fill(within(machines).getByLabelText('Disk (GB)'), '20');
    await save();

    const saved = written(await waitForSave(sent));
    expect([saved['cores'], saved['disk']]).toEqual([4, 20]);
  });

  it('shows a draft’s problem with the whole environment atop Toolchains, and holds back two with no language', async () => {
    taskBackend({
      answer: () =>
        HttpResponse.json({
          version: '5e6f',
          errors: [{ path: ['environment'], message: 'Name at most 8 languages.' }],
          held_back: [],
        }),
    });
    const { submissions } = await openTask();

    fill(within(submissions).getByLabelText('Most submissions'), '20');
    await save();
    await screen.findByText(/Saved as a draft/);
    const toolchains = screen.getByRole('region', { name: 'Toolchains' });
    expect(within(toolchains).getByText('Name at most 8 languages.')).toBeVisible();

    const add = within(toolchains).getByRole('button', { name: 'Add a language' });
    await userEvent.click(add);
    await userEvent.click(add);
    const bar = screen.getByRole('region', { name: 'Save the task' });
    expect(bar).toHaveTextContent(
      'Fix before saving: Two toolchains have no language.',
    );
    expect(within(bar).getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(within(toolchains).queryByText(/Two toolchains/)).toBeNull();
  });

  it('refuses the save, rather than merging, when someone else saved the settings first', async () => {
    const theirs = TASK.replace('time_limit: 2', 'time_limit: 5');
    const { sent } = taskBackend({ conflictWith: theirs, form: CHECKED });
    const { inputs, submissions } = await openTask();

    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    fill(within(submissions).getByLabelText('Most submissions'), '20');
    await save();

    expect(await screen.findByRole('button', { name: 'Reload' })).toBeVisible();
    expect(screen.queryByRole('list', { name: 'Fields that differ' })).toBeNull();
    expect(sent).toHaveLength(1);
    expect(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/)).toHaveValue('3');
  });
});

describe('the cards while the task is being changed', { timeout: 30_000 }, () => {
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  it('keep what was changed, and do not spin, when the tab comes back, and meet someone else’s save at the save', async () => {
    const { sent, elsewhere } = taskBackend({ form: CHECKED });
    const { inputs, submissions } = await openTask();
    openStream();
    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    fill(within(submissions).getByLabelText('Most submissions'), '20');

    elsewhere(TASK.replace('time_limit: 2', 'time_limit: 5'));
    await afterAnswers(comeBackToTab);

    const cards = screen.getByRole('region', { name: 'Inputs' });
    expect(fieldIn(cards, 'Time limit (seconds)', /^Time limit/)).toHaveValue('3');
    expect(
      within(screen.getByRole('region', { name: 'Submissions' })).getByLabelText(
        'Most submissions',
      ),
    ).toHaveValue('20');
    const bar = screen.getByRole('region', { name: 'Save the task' });
    const button = within(bar).getByRole('button', { name: 'Save' });
    expect(button).not.toHaveAttribute('data-loading');
    expect(button).toBeEnabled();

    await userEvent.click(button);

    expect(await screen.findByRole('button', { name: 'Reload' })).toBeVisible();
    expect(sent[0]?.request?.token).toBe('token-task');
  });
});

describe('reloading at a conflict', { timeout: 30_000 }, () => {
  it('drops my changes and shows the settings as they are now', async () => {
    const theirs = TASK.replace('time_limit: 2', 'time_limit: 5');
    taskBackend({ conflictWith: theirs, form: CHECKED });
    const { submissions } = await openTask();

    fill(within(submissions).getByLabelText('Most submissions'), '20');
    await save();
    await userEvent.click(await screen.findByRole('button', { name: 'Reload' }));

    await waitFor(() =>
      expect(screen.queryByRole('region', { name: 'Save the task' })).toBeNull(),
    );
    const inputs = await screen.findByRole('region', { name: 'Inputs' });
    expect(await within(inputs).findByDisplayValue('5')).toBeVisible();
    expect(
      within(screen.getByRole('region', { name: 'Submissions' })).getByLabelText(
        'Most submissions',
      ),
    ).toHaveValue('50');
  });
});

describe('typing kept while the task is read again', { timeout: 30_000 }, () => {
  const mostSubmissions = () =>
    within(screen.getByRole('region', { name: 'Submissions' })).getByLabelText(
      'Most submissions',
    );

  /**
   * Save, the reads of the workflow after it answered by `reread` a while after
   * the first is asked for, and wait until the cards can be changed again.
   */
  async function saveRereading(reread: () => Response) {
    let asked = 0;
    server.use(
      http.get(`${TASK_API}/workflow-form`, async () => {
        asked += 1;
        await delay(300);
        return reread();
      }),
    );
    await save();
    await expect.poll(() => asked).toBeGreaterThan(0);
    await waitFor(() => expect(mostSubmissions()).toBeEnabled());
  }

  it('keeps what is typed after a save when the workflow is then read as changed', async () => {
    taskBackend({ form: CHECKED });
    await openTask();
    fill(mostSubmissions(), '20');
    await saveRereading(() => HttpResponse.json({ ...CHECKED, newer: 'v3' }));

    fill(mostSubmissions(), '33');
    await act(() => delay(400));

    expect(mostSubmissions()).toHaveValue('33');
    expect(screen.getByRole('region', { name: 'Save the task' })).toBeVisible();
  });

  it('keeps what is typed, and the workflow’s cards, when reading the workflow fails after a save', async () => {
    taskBackend({ form: CHECKED });
    await openTask();
    fill(mostSubmissions(), '20');
    await saveRereading(() => problem(502, 'forgejo_unavailable'));

    fill(mostSubmissions(), '33');
    await act(() => delay(400));

    expect(mostSubmissions()).toHaveValue('33');
    expect(screen.getByRole('region', { name: 'Scoring' })).toBeVisible();
  });

  it('keeps what is typed when the statement is saved after someone else saved the settings, and says so at the save', async () => {
    const { elsewhere } = taskBackend({ form: CHECKED });
    await openTask();
    fill(mostSubmissions(), '20');
    elsewhere(TASK.replace('time_limit: 2', 'time_limit: 5'));

    await userEvent.click(
      await screen.findByRole('textbox', { name: 'Statement source' }),
    );
    await userEvent.keyboard('hello');
    await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));
    await screen.findByText('Saved and published as publication 4.');
    await waitFor(() =>
      expect(screen.getByRole('textbox', { name: 'Statement source' })).toBeEnabled(),
    );

    expect(mostSubmissions()).toHaveValue('20');
    await save();
    expect(await screen.findByRole('button', { name: 'Reload' })).toBeVisible();
  });

  it('keeps what is typed when the workflow, never read, is read again', async () => {
    taskBackend({ form: CHECKED });
    let asked = 0;
    server.use(
      http.get(`${TASK_API}/workflow-form`, async () => {
        asked += 1;
        if (asked > 1) await delay(300);
        return problem(502, 'forgejo_unavailable');
      }),
    );
    await openTask();
    const before = asked;
    fill(mostSubmissions(), '20');

    await userEvent.click(
      await screen.findByRole('textbox', { name: 'Statement source' }),
    );
    await userEvent.keyboard('hello');
    await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));
    await screen.findByText('Saved and published as publication 4.');
    await expect.poll(() => asked).toBeGreaterThan(before);
    await act(() => delay(400));

    expect(mostSubmissions()).toHaveValue('20');
  });

  describe('while a save’s packages are prepared', () => {
    let status: Preparation['status'] | null;
    beforeEach(() => {
      status = 'preparing';
    });

    const timeLimit = () =>
      fieldIn(
        screen.getByRole('region', { name: 'Inputs' }),
        'Time limit (seconds)',
        /^Time limit/,
      );

    /** Saves the cards, and waits until its draft is written and they can be changed. */
    async function saveDraft() {
      await save();
      await screen.findByText(/Preparing packages/);
      await waitFor(() => expect(timeLimit()).toBeEnabled());
    }

    async function publishes() {
      status = 'ready';
      await screen.findByText('Saved and published as publication 4.', undefined, {
        timeout: 5_000,
      });
    }

    /** Chooses a new file for the checker, in place of the one there. */
    async function choose(checker: HTMLElement, name: string, text: string) {
      await userEvent.click(
        await within(checker).findByRole('button', { name: 'Replace checker' }),
      );
      await userEvent.upload(
        within(checker).getByLabelText('checker: a new file'),
        new File([text], name),
      );
      await within(checker).findByText(`${name}, ${String(text.length)} B`);
    }

    const changed = () => screen.queryByRole('list', { name: 'What changed' });

    it('saves what is typed over its own save that left a run’s cell empty', async () => {
      const content = `${TASK}runs:
  - {memory_limit: 64, greeting: hi}
  - {memory_limit: 128, greeting: hello}
`;
      const { sent } = taskBackend({ content, form: CHECKED, preparing: () => status });
      await openTask();
      const runs = screen.getByRole('region', { name: 'Runs' });
      fill(within(runs).getByLabelText('greeting of row 2'), '');
      await saveDraft();
      expect(written(sent[0])['runs']).toEqual([
        { memory_limit: 64, greeting: 'hi' },
        { memory_limit: 128 },
      ]);

      fill(mostSubmissions(), '33');
      await publishes();
      await act(() => delay(200));
      await save();
      await expect.poll(() => sent.length).toBe(2);
      expect(sent[1]?.request?.token).toBe('token-published-1');
    });

    it('has nothing left to save once the draft is written, before they are ready', async () => {
      taskBackend({ form: CHECKED, preparing: () => status });
      await openTask();
      fill(mostSubmissions(), '20');
      await saveDraft();
      expect(changed()).toBeNull();

      await publishes();
      expect(changed()).toBeNull();
      expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
      expect(mostSubmissions()).toHaveValue('20');
    });

    it('does not offer to publish the draft, which publishes on its own', async () => {
      taskBackend({ form: CHECKED, preparing: () => status });
      server.use(...signedInAs('manager', { task: { ...publishedTask, draft: true } }));
      status = null;
      await openTask();
      expect(await screen.findByRole('button', { name: 'Publish it' })).toBeVisible();
      status = 'preparing';
      fill(timeLimit(), '3');
      await saveDraft();
      expect(screen.queryByRole('button', { name: 'Publish it' })).toBeNull();

      status = 'refused';
      await screen.findAllByText(/numpy has no such version/, undefined, {
        timeout: 5_000,
      });
      expect(screen.getByRole('button', { name: 'Publish it' })).toBeVisible();
    });

    it('keeps what is typed, and saves it over what they were prepared for', async () => {
      const { sent } = taskBackend({ form: CHECKED, preparing: () => status });
      await openTask();
      fill(mostSubmissions(), '20');
      await saveDraft();

      fill(mostSubmissions(), '33');
      await publishes();
      await act(() => delay(200));
      expect(mostSubmissions()).toHaveValue('33');

      await save();
      await expect.poll(() => sent.length).toBe(2);
      expect(sent[1]?.request?.token).toBe('token-published-1');
      expect(written(sent[1])['submissions']).toMatchObject({ max: 33 });
    });

    it('saves again before they are ready, over its own draft', async () => {
      const { sent } = taskBackend({ form: CHECKED, preparing: () => status });
      await openTask();
      fill(mostSubmissions(), '20');
      await saveDraft();

      fill(mostSubmissions(), '33');
      await save();
      await expect.poll(() => sent.length).toBe(2);
      expect(sent[1]?.request?.token).toBe('token-1');
      await waitFor(() => expect(changed()).toBeNull());
      expect(screen.queryByRole('button', { name: 'Reload' })).toBeNull();
      await publishes();
    });

    it('saves again as they are published, before the page has heard of it', async () => {
      const { sent } = taskBackend({ form: CHECKED, preparing: () => status });
      await openTask();
      fill(mostSubmissions(), '20');
      await saveDraft();

      fill(mostSubmissions(), '33');
      status = 'ready';
      await save();
      await waitFor(() => expect(changed()).toBeNull());
      expect(screen.queryByRole('button', { name: 'Reload' })).toBeNull();
      expect(sent.at(-1)?.request?.token).toBe('token-published-1');
      expect(written(sent.at(-1))['submissions']).toMatchObject({ max: 33 });
    });

    it('meets someone else’s save at the save, as ever', async () => {
      const { elsewhere } = taskBackend({ form: CHECKED, preparing: () => status });
      await openTask();
      fill(mostSubmissions(), '20');
      await saveDraft();

      fill(mostSubmissions(), '33');
      elsewhere(TASK.replace('time_limit: 2', 'time_limit: 5'));
      await save();
      expect(await screen.findByRole('button', { name: 'Reload' })).toBeVisible();
      expect(mostSubmissions()).toHaveValue('33');
    });

    it('saves a fix after they could not be prepared, the first change being in the draft', async () => {
      const { sent } = taskBackend({ form: CHECKED, preparing: () => status });
      await openTask();
      fill(mostSubmissions(), '20');
      await saveDraft();
      status = 'refused';
      const answer = await screen.findByText(/numpy has no such version/, undefined, {
        timeout: 5_000,
      });
      expect(changed()).toBeNull();

      fill(mostSubmissions(), '33');
      expect(answer).toBeVisible();
      status = 'preparing';
      await save();
      await expect.poll(() => sent.length).toBe(2);
      expect(sent[1]?.request?.token).toBe('token-1');
      await waitFor(() => expect(changed()).toBeNull());
      expect(screen.queryByRole('button', { name: 'Reload' })).toBeNull();
    });

    it('goes back to the draft on Discard, and still hears of its publication', async () => {
      taskBackend({ form: CHECKED, preparing: () => status });
      await openTask();
      fill(mostSubmissions(), '20');
      await saveDraft();

      fill(mostSubmissions(), '33');
      await userEvent.click(
        await screen.findByRole('button', { name: 'Discard changes' }),
      );
      expect(mostSubmissions()).toHaveValue('20');
      expect(changed()).toBeNull();
      await publishes();
      expect(mostSubmissions()).toHaveValue('20');
    });

    it.each(['ready', 'refused'] as const)(
      'sends no file of the draft again, which has no Undo any more: %s',
      async (ends) => {
        const { sent, checker } = await openWithChecker(CHECKED, {
          preparing: () => status,
        });
        await choose(checker, 'checker.py', 'print(1)\n');
        await saveDraft();
        expect(
          within(checker).queryByRole('button', {
            name: 'Undo the new file of checker',
          }),
        ).toBeNull();

        status = ends;
        await screen.findByText(
          ends === 'ready'
            ? 'Saved and published as publication 4.'
            : /numpy has no such version/,
          undefined,
          { timeout: 5_000 },
        );
        fill(timeLimit(), '3');
        await save();
        await expect.poll(() => sent.length).toBe(2);
        expect(sent[1]?.changes).toEqual([]);
        expect(written(sent[1])['inputs']).toMatchObject({
          checker: 'checker/checker.py',
        });
      },
    );

    it('saves a file chosen since over the one in the draft', async () => {
      const { sent, checker } = await openWithChecker(CHECKED, {
        preparing: () => status,
      });
      await choose(checker, 'checker.py', 'print(1)\n');
      await saveDraft();
      await choose(checker, 'other.py', 'print(2)\n');
      await publishes();
      await save();
      await expect.poll(() => sent.length).toBe(2);
      expect(sent[1]?.changes.map(({ path, token }) => [path, token])).toEqual([
        ['checker/other.py', null],
        ['checker/checker.py', 'token-checker/checker.py-1'],
      ]);
    });

    it('puts back the one in the draft on Undo of a file chosen since', async () => {
      const { sent, checker } = await openWithChecker(CHECKED, {
        preparing: () => status,
      });
      await choose(checker, 'checker.py', 'print(1)\n');
      await saveDraft();
      await choose(checker, 'other.py', 'print(2)\n');
      await publishes();
      await userEvent.click(
        within(checker).getByRole('button', { name: 'Undo the new file of checker' }),
      );
      expect(changed()).toBeNull();

      fill(timeLimit(), '3');
      await save();
      await expect.poll(() => sent.length).toBe(2);
      expect(sent[1]?.changes).toEqual([]);
      expect(written(sent[1])['inputs']).toMatchObject({
        checker: 'checker/checker.py',
      });
    });

    it('saves a file of the same name chosen since, over the one in the draft', async () => {
      const { sent, checker } = await openWithChecker(CHECKED, {
        preparing: () => status,
      });
      await choose(checker, 'checker.cpp', 'first');
      await saveDraft();
      await choose(checker, 'checker.cpp', 'the second');
      await publishes();
      await save();
      await expect.poll(() => sent.length).toBe(2);
      expect(sent[1]?.changes.map(({ path, token }) => [path, token])).toEqual([
        ['checker/checker.cpp', 'token-checker/checker.cpp-1'],
      ]);
    });
  });

  it('keeps the cards as saved when the task cannot be read after the save', async () => {
    const { sent } = taskBackend({ form: CHECKED });
    server.use(
      http.get(`${TASK_API}/request`, () =>
        sent.length > 0 ? problem(503, 'unavailable') : undefined,
      ),
    );
    await openTask();
    fill(mostSubmissions(), '20');
    await save();
    await screen.findByText('Saved and published as publication 4.');
    await waitFor(() => expect(mostSubmissions()).toBeEnabled(), { timeout: 5_000 });

    expect(mostSubmissions()).toHaveValue('20');
    expect(screen.queryByRole('list', { name: 'What changed' })).toBeNull();
  });

  it('lets a file go once theirs is kept at a conflict, so the next save does not send it', async () => {
    const { checker } = await openWithChecker(CHECKED);
    let theirs = false;
    server.use(
      http.get(`${TASK_API}/files/:path`, ({ params }) =>
        decodeURIComponent(String(params['path'])) === 'checker/checker.cpp'
          ? HttpResponse.json(
              fileContent({
                path: 'checker/checker.cpp',
                content: 'x',
                token: theirs ? 'token-theirs' : 'token-checker',
              }),
            )
          : undefined,
      ),
      http.post(`${TASK_API}/save`, () => {
        theirs = true;
        return problem(409, 'conflict');
      }),
    );
    await userEvent.click(
      within(checker).getByRole('button', { name: 'Replace checker' }),
    );
    await userEvent.upload(
      within(checker).getByLabelText('checker: a new file'),
      new File(['int main(){}'], 'checker.cpp'),
    );
    await save();

    await userEvent.click(
      await screen.findByRole('button', { name: 'Save the merged version' }),
    );

    await waitFor(() =>
      expect(screen.queryByRole('region', { name: 'Save the task' })).toBeNull(),
    );
  });
});

/** The first save sent, once it has been. */
async function waitForSave(sent: SaveRequest[]): Promise<SaveRequest> {
  await expect.poll(() => sent.length).toBeGreaterThan(0);
  return sent[0] as SaveRequest;
}

describe('the save’s answer', { timeout: 30_000 }, () => {
  it('stands in the page at the bar’s place once nothing is left to save, with Close', async () => {
    taskBackend({ form: CHECKED });
    const { inputs } = await openTask();

    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    // While there is something to save, the bar stays in view at the window's foot.
    expect(bar).not.toHaveClass(/saveSettled/);
    await save();

    expect(
      await screen.findByText('Saved and published as publication 4.'),
    ).toBeVisible();
    const answer = screen.getByRole('region', { name: 'Save the task' });
    await waitFor(() => expect(answer).toHaveClass(/saveSettled/));
    await userEvent.click(
      within(answer).getByRole('button', { name: 'Close the save’s answer' }),
    );
    expect(screen.queryByRole('region', { name: 'Save the task' })).toBeNull();
  });

  it('goes once something is changed again, rather than standing beside changes it does not cover', async () => {
    taskBackend({ form: CHECKED });
    const { inputs } = await openTask();

    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    await save();
    expect(
      await screen.findByText('Saved and published as publication 4.'),
    ).toBeVisible();
    await waitFor(() =>
      expect(screen.getByRole('region', { name: 'Save the task' })).toHaveClass(
        /saveSettled/,
      ),
    );

    fill(
      fieldIn(
        screen.getByRole('region', { name: 'Inputs' }),
        'Time limit (seconds)',
        /^Time limit/,
      ),
      '4',
    );
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    await waitFor(() =>
      expect(bar).not.toHaveTextContent('Saved and published as publication 4.'),
    );
    expect(bar).not.toHaveClass(/saveSettled/);
    expect(within(bar).getByRole('button', { name: 'Save' })).toBeEnabled();
  });

  it('leaves nothing to save once a confirmed publish answered, while the task is read again', async () => {
    let release = () => {};
    const readAfterSave = new Promise<void>((resolve) => {
      release = resolve;
    });
    let asked = false;
    taskBackend({
      form: CHECKED,
      readAfterSave,
      answer: () => {
        if (asked) return HttpResponse.json(PUBLISHED);
        asked = true;
        return problem(409, 'confirmation_required', {
          detail: 'The contest is running and this changes how the task grades.',
          changes: ['limits.time changed'],
          regrades: 2,
        });
      },
    });
    const { inputs } = await openTask();

    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    await save();
    const bar = screen.getByRole('region', { name: 'Save the task' });
    await userEvent.click(
      await within(bar).findByRole('button', { name: 'Publish the change' }),
    );

    expect(
      await screen.findByText('Saved and published as publication 4.'),
    ).toBeVisible();
    // The task is still being read again, and nothing is left to save.
    expect(bar).not.toHaveTextContent(/to save/);
    expect(within(bar).queryByRole('button', { name: 'Save' })).toBeNull();
    expect(within(bar).queryByRole('button', { name: 'Discard changes' })).toBeNull();

    release();
    await waitFor(() =>
      expect(screen.getByRole('region', { name: 'Save the task' })).toHaveClass(
        /saveSettled/,
      ),
    );
    expect(screen.getByRole('region', { name: 'Save the task' })).toHaveTextContent(
      'Saved and published as publication 4.',
    );
  });

  it('stays in view while it asks to publish or keep a draft, with no Close', async () => {
    taskBackend({
      form: CHECKED,
      answer: () =>
        problem(409, 'confirmation_required', {
          detail: 'The contest is running and this changes how the task grades.',
          changes: ['limits.time changed'],
          regrades: 2,
        }),
    });
    const { inputs } = await openTask();

    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    await save();
    const bar = screen.getByRole('region', { name: 'Save the task' });
    expect(
      await within(bar).findByRole('button', { name: 'Publish the change' }),
    ).toBeVisible();
    expect(bar).not.toHaveClass(/saveSettled/);
    expect(
      within(bar).queryByRole('button', { name: 'Close the save’s answer' }),
    ).toBeNull();
  });

  it('holds the cards as they were asked about while the question stands, its two answers the only way on', async () => {
    taskBackend({
      form: CHECKED,
      answer: () =>
        problem(409, 'confirmation_required', {
          detail: 'The contest is running, so this save asks before it publishes.',
          changes: [],
          regrades: 0,
          ...unchanged,
          asked: 'b1c2d3e:12',
        }),
    });
    const { inputs } = await openTask();

    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    await save();
    const bar = screen.getByRole('region', { name: 'Save the task' });
    expect(
      await within(bar).findByRole('button', { name: 'Publish the change' }),
    ).toBeVisible();
    expect(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/)).toBeDisabled();
    expect(within(bar).queryByRole('button', { name: 'Save' })).toBeNull();
    expect(within(bar).getByRole('button', { name: 'Discard changes' })).toBeEnabled();
  });
});

function runForm(workflow: string, inputs: DeclaredInput[]): WorkflowForm {
  return {
    workflow,
    problem: null,
    newer: null,
    inputs,
    yanked: null,
    text_values: [],
    value_words: {},
    limits: { max: 50, count: 1, per: 30 },
  };
}

async function who(inputs: HTMLElement, id: string, gives: string) {
  await userEvent.selectOptions(fieldIn(inputs, id, 'Who gives it'), gives);
}

describe('going from one task to another', { timeout: 30_000 }, () => {
  it('leaves a save’s answer, and the cards it saved, with the task they are about', async () => {
    taskBackend({ form: CHECKED });
    const { router } = renderApp('/orgs/acme/contests/spring/tasks/sum');
    const inputs = await screen.findByRole('region', { name: 'Inputs' });
    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');
    await save();
    await screen.findByText(/^Saved and published/);

    server.use(
      http.get(`${TASK_API}/request`, () =>
        HttpResponse.json(taskRequestOf(requestOf(TASK), 'token-max')),
      ),
    );
    await act(() => router.navigate('/orgs/acme/contests/spring/tasks/max'));

    const opened = await screen.findByRole('region', { name: 'Inputs' });
    expect(fieldIn(opened, 'Time limit (seconds)', /^Time limit/)).toHaveValue('2');
    expect(screen.queryByText(/^Saved and published/)).toBeNull();
    expect(screen.queryByRole('region', { name: 'Save the task' })).toBeNull();
  });

  it('keeps what is typed when a link opens another card of the same task', async () => {
    taskBackend({ form: CHECKED });
    const { router } = renderApp('/orgs/acme/contests/spring/tasks/sum');
    const inputs = await screen.findByRole('region', { name: 'Inputs' });
    fill(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/), '3');

    await act(() =>
      router.navigate('/orgs/acme/contests/spring/tasks/sum?card=scoring'),
    );

    expect(inputs).toBeVisible();
    expect(fieldIn(inputs, 'Time limit (seconds)', /^Time limit/)).toHaveValue('3');
  });
});

describe('islands, cartpole and tour', { timeout: 60_000 }, () => {
  it('saves islands’ inputs and its runs, each file at the path the editor names', async () => {
    const { sent } = taskBackend({
      content: 'name: Islands\nworkflow: unicon/classic@v6\n',
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('language', 'enum', {
          options: [
            { id: 'cpp', name: 'C++' },
            { id: 'python', name: 'Python' },
          ],
        }),
        declared('time_limit', 'number'),
        declared('memory_limit', 'number'),
        declared('input', 'file'),
        declared('answer', 'file'),
      ]),
    });
    const { inputs } = await openTask();

    await who(inputs, 'code', 'The contestant gives it');
    fill(fieldIn(inputs, 'code', 'Label shown to contestants'), 'Your solution');
    fill(fieldIn(inputs, 'code', 'Maximum size'), '1MB');
    await who(inputs, 'language', 'The contestant gives it');
    const language = within(inputs).getByRole('group', { name: 'language' });
    await userEvent.click(within(language).getByRole('checkbox', { name: 'C++' }));
    await userEvent.click(within(language).getByRole('checkbox', { name: 'Python' }));
    await userEvent.selectOptions(
      within(language).getByRole('combobox', { name: 'Default' }),
      'cpp',
    );
    fill(fieldIn(inputs, 'time_limit', 'time_limit'), '2');
    fill(fieldIn(inputs, 'memory_limit', 'memory_limit'), '256');
    await who(inputs, 'input', 'You set one for each run');
    await who(inputs, 'answer', 'You set one for each run');

    const runs = screen.getByRole('region', { name: 'Runs' });
    await userEvent.upload(
      within(runs).getByLabelText('File for row 1 input'),
      new File(['1'], '1.in'),
    );
    await userEvent.upload(
      within(runs).getByLabelText('File for row 1 answer'),
      new File(['2'], '1.ans'),
    );
    await userEvent.click(within(runs).getByRole('button', { name: 'Add a row' }));
    await userEvent.upload(
      within(runs).getByLabelText('File for row 2 input'),
      new File(['3'], '2.in'),
    );
    await userEvent.upload(
      within(runs).getByLabelText('File for row 2 answer'),
      new File(['4'], '2.ans'),
    );
    expect(runs).toHaveTextContent('This makes 2 runs.');
    await save();

    expect(written(sent[0])).toMatchObject({
      name: 'Islands',
      workflow: 'unicon/classic@v6',
      inputs: {
        code: { contestant: { label: 'Your solution', max_size: '1MB' } },
        language: { contestant: { options: ['cpp', 'python'], default: 'cpp' } },
        time_limit: 2,
        memory_limit: 256,
      },
      runs: [
        { input: 'runs/1/input/1.in', answer: 'runs/1/answer/1.ans' },
        { input: 'runs/2/input/2.in', answer: 'runs/2/answer/2.ans' },
      ],
    });
    const planned = sent[0]?.changes.map((change) => change.path) ?? [];
    expect(planned).toEqual(
      expect.arrayContaining([
        'runs/1/input/1.in',
        'runs/1/answer/1.ans',
        'runs/2/input/2.in',
        'runs/2/answer/2.ans',
      ]),
    );
  });

  it('keeps Save waiting until a chosen run file has been read', async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { sent } = taskBackend({
      content: 'name: Islands\nworkflow: unicon/classic@v6\n',
      form: runForm('unicon/classic@v6', [
        declared('time_limit', 'number'),
        declared('input', 'file'),
      ]),
    });
    server.use(
      http.get(`${TASK_API}/files/:path`, async ({ params }) => {
        const path = decodeURIComponent(String(params['path']));
        if (path !== 'runs/1/input/1.in') return undefined;
        await gate;
        return problem(404, 'not_found');
      }),
    );
    const { inputs } = await openTask();
    fill(fieldIn(inputs, 'time_limit', 'time_limit'), '2');
    await who(inputs, 'input', 'You set one for each run');
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    const runs = screen.getByRole('region', { name: 'Runs' });
    await userEvent.upload(
      within(runs).getByLabelText('File for row 1 input'),
      new File(['1'], '1.in'),
    );
    expect(within(bar).getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(sent).toHaveLength(0);
    release();
    await waitFor(() =>
      expect(within(bar).getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await save();
    expect(sent[0]?.changes.map((change) => change.path)).toEqual(
      expect.arrayContaining(['runs/1/input/1.in']),
    );
  });

  it('clears a discarded upload when a run cell’s file is removed', async () => {
    taskBackend({
      content: 'name: Tests\nworkflow: unicon/classic@v6\nruns:\n  - {input: ""}\n',
      form: runForm('unicon/classic@v6', [declared('input', 'file')]),
    });
    await openTask();
    const runs = screen.getByRole('region', { name: 'Runs' });
    await userEvent.upload(
      within(runs).getByLabelText('File for row 1 input'),
      new File(['1'], '1.in'),
    );
    await within(runs).findByText('New');
    await userEvent.click(
      within(runs).getByRole('button', { name: 'Actions for row 1 input' }),
    );
    await userEvent.click(screen.getByRole('menuitem', { name: 'Remove' }));
    expect(within(runs).getByLabelText('File for row 1 input')).toBeVisible();
    expect(within(runs).queryByText('1.in')).toBeNull();
  });

  it('replaces a run cell’s new file before the save with another, writing only the last and taking out the old', async () => {
    const { sent } = taskBackend({
      content:
        'name: Tests\nworkflow: unicon/classic@v6\nruns:\n  - {input: runs/1/input/1.in}\n  - {input: runs/2/input/old.txt}\n',
      form: runForm('unicon/classic@v6', [declared('input', 'file')]),
    });
    server.use(
      http.get(`${TASK_API}/files/:path`, ({ params }) =>
        decodeURIComponent(String(params['path'])) === 'runs/2/input/old.txt'
          ? HttpResponse.json(
              fileContent({
                path: 'runs/2/input/old.txt',
                content: 'old\n',
                token: 'token-old',
              }),
            )
          : undefined,
      ),
    );
    await openTask();
    const runs = screen.getByRole('region', { name: 'Runs' });
    const replace = async (file: File) => {
      await userEvent.click(
        within(runs).getByRole('button', { name: 'Actions for row 2 input' }),
      );
      await userEvent.click(screen.getByRole('menuitem', { name: 'Replace' }));
      await userEvent.upload(
        within(await screen.findByRole('dialog')).getByLabelText(
          'File for row 2 input',
        ),
        file,
      );
      await within(runs).findByText(file.name);
    };
    await replace(new File(['a'], 'a.txt'));
    await replace(new File(['b'], 'b.txt'));
    await save();

    const body = await waitForSave(sent);
    expect(written(body)['runs']).toEqual([
      { input: 'runs/1/input/1.in' },
      { input: 'runs/2/input/b.txt' },
    ]);
    expect(
      body.changes.map((change) => [change.path, change.remove, change.token]),
    ).toEqual([
      ['runs/2/input/b.txt', false, null],
      ['runs/2/input/old.txt', true, 'token-old'],
    ]);
  });

  it('saves a run’s file replaced by another of the same name', async () => {
    const { sent } = taskBackend({
      content:
        'name: Tests\nworkflow: unicon/classic@v6\nruns:\n  - {input: runs/1/input/1.in}\n',
      form: runForm('unicon/classic@v6', [declared('input', 'file')]),
    });
    server.use(
      http.get(`${TASK_API}/files/:path`, () =>
        HttpResponse.json(
          fileContent({
            path: 'runs/1/input/1.in',
            content: 'old\n',
            token: 'token-old',
          }),
        ),
      ),
    );
    await openTask();
    const runs = screen.getByRole('region', { name: 'Runs' });
    await userEvent.click(
      within(runs).getByRole('button', { name: 'Actions for row 1 input' }),
    );
    await userEvent.click(screen.getByRole('menuitem', { name: 'Replace' }));
    await userEvent.upload(
      within(await screen.findByRole('dialog')).getByLabelText('File for row 1 input'),
      new File(['new'], '1.in'),
    );
    await within(runs).findByText('New');

    const bar = await save();
    expect(bar).toHaveTextContent('Runs');
    expect((await waitForSave(sent)).changes).toEqual([
      expect.objectContaining({ path: 'runs/1/input/1.in', token: 'token-old' }),
    ]);
  });

  it('saves every file of a folder chosen for a run', async () => {
    const { sent } = taskBackend({
      content: 'name: Tests\nworkflow: unicon/classic@v6\nruns:\n  - {data: ""}\n',
      form: runForm('unicon/classic@v6', [declared('data', 'folder')]),
    });
    await openTask();
    const runs = screen.getByRole('region', { name: 'Runs' });
    await userEvent.click(
      within(runs).getByRole('button', { name: 'Actions for row 1 data' }),
    );
    await userEvent.click(screen.getByRole('menuitem', { name: 'Replace' }));
    const inFolder = ['a.csv', 'b.csv'].map((name) => {
      const chosen = new File(['1'], name);
      Object.defineProperty(chosen, 'webkitRelativePath', { value: `mine/${name}` });
      return chosen;
    });
    await userEvent.upload(
      within(await screen.findByRole('dialog')).getByLabelText(
        'File for row 1 data: a folder',
      ),
      inFolder,
    );
    await within(runs).findByText('New');

    await save();
    const body = await waitForSave(sent);
    expect(written(body)['runs']).toEqual([{ data: 'runs/1/data/mine/' }]);
    expect(body.changes.map((change) => change.path)).toEqual([
      'runs/1/data/mine/a.csv',
      'runs/1/data/mine/b.csv',
    ]);
  });

  it('pairs two test files in one row and stages both in the task’s save', async () => {
    const { sent } = taskBackend({
      content: 'name: Tests\nworkflow: unicon/classic@v6\n',
      form: runForm('unicon/classic@v6', [
        declared('input', 'file'),
        declared('answer', 'file'),
      ]),
    });
    const { inputs } = await openTask();
    await who(inputs, 'input', 'You set one for each run');
    await who(inputs, 'answer', 'You set one for each run');
    const runs = screen.getByRole('region', { name: 'Runs' });
    await userEvent.upload(within(runs).getByLabelText('Batch add'), [
      new File(['1'], '1.in'),
      new File(['2'], '1.ans'),
    ]);
    expect(within(runs).getByText('Where these files go')).toBeVisible();
    await userEvent.click(within(runs).getByRole('button', { name: 'Add these' }));
    await waitFor(() => expect(within(runs).getAllByText('New')).toHaveLength(2));
    await save();
    expect(written(sent[0])).toMatchObject({
      runs: [{ input: 'runs/1/input/1.in', answer: 'runs/1/answer/1.ans' }],
    });
    expect(sent[0]?.changes.map((change) => change.path)).toEqual(
      expect.arrayContaining(['runs/1/input/1.in', 'runs/1/answer/1.ans']),
    );
  });

  it('keeps a test chosen for a batch when another of its name is chosen after it', async () => {
    taskBackend({
      content: 'name: Tests\nworkflow: unicon/classic@v6\n',
      form: runForm('unicon/classic@v6', [
        declared('input', 'file'),
        declared('answer', 'file'),
      ]),
    });
    const { inputs } = await openTask();
    await who(inputs, 'input', 'You set one for each run');
    await who(inputs, 'answer', 'You set one for each run');
    const runs = screen.getByRole('region', { name: 'Runs' });
    const batch = within(runs).getByLabelText('Batch add');
    await userEvent.upload(batch, new File(['sample'], '1.in'));
    await userEvent.upload(batch, new File(['test'], '1.in'));

    expect(
      within(runs).getByText(
        'Two files fill the same cell: 1.in. Add one first, then the other.',
      ),
    ).toBeVisible();
    expect(within(runs).getByRole('button', { name: 'Add these' })).toBeDisabled();
    const [first] = within(runs).getAllByRole('button', { name: 'Remove 1.in' });
    if (first === undefined) throw new Error('Each file chosen can be taken out.');
    await userEvent.click(first);
    expect(within(runs).getByRole('button', { name: 'Add these' })).toBeEnabled();
  });

  it('saves tour with the contestant’s route in parts, each titled, and each test naming its part', async () => {
    const { sent } = taskBackend({
      content: 'name: Tour\nworkflow: unicon/tour@v1\n',
      form: runForm('unicon/tour@v1', [
        declared('best', 'number'),
        declared('input', 'file'),
        declared('route', 'file'),
      ]),
    });
    const { inputs } = await openTask();

    fill(fieldIn(inputs, 'best', 'best'), '1200');
    await who(inputs, 'input', 'You set one for each run');
    await who(inputs, 'route', 'The contestant gives it');
    const route = within(inputs).getByRole('group', { name: 'route' });
    await userEvent.click(within(route).getByRole('button', { name: 'Add a part' }));
    await userEvent.click(within(route).getByRole('button', { name: 'Add a part' }));
    fill(within(route).getByRole('textbox', { name: 'Title of part 1' }), 'Small grid');
    fill(within(route).getByRole('textbox', { name: 'Title of part 2' }), 'Big grid');
    fill(
      within(route).getByRole('textbox', { name: 'Maximum size of part 2' }),
      '50MB',
    );

    const runs = screen.getByRole('region', { name: 'Runs' });
    expect(
      within(runs).getByRole('combobox', { name: 'Part for row 1 route' }),
    ).toHaveValue('1');
    await userEvent.upload(
      within(runs).getByLabelText('File for row 1 input'),
      new File(['a'], '1.in'),
    );
    await userEvent.click(within(runs).getByRole('button', { name: 'Add a row' }));
    await userEvent.upload(
      within(runs).getByLabelText('File for row 2 input'),
      new File(['b'], '2.in'),
    );
    await userEvent.selectOptions(
      within(runs).getByRole('combobox', { name: 'Part for row 2 route' }),
      'Part 2: Big grid',
    );
    await save();

    expect(written(sent[0])).toMatchObject({
      inputs: {
        best: 1200,
        route: {
          contestant: {
            parts: [{ title: 'Small grid' }, { title: 'Big grid', max_size: '50MB' }],
          },
        },
      },
      runs: [
        { input: 'runs/1/input/1.in', route: 1 },
        { input: 'runs/2/input/2.in', route: 2 },
      ],
    });
  });

  it('keeps each test, group and check on its part when an earlier part is removed', async () => {
    const { sent } = taskBackend({
      content: `name: Tour
workflow: unicon/tour@v1
inputs:
  route: {contestant: {parts: [{title: A}, {title: B}, {title: C}]}}
runs:
  - {input: 1.in, route: 1}
  - {input: 2.in, route: 2}
  - {input: 3.in, route: 3}
scoring:
  groups:
    hard: {route: 3}
checks:
  - submit: {route: [a.txt, b.txt, c.txt]}
    expect: {score: 1}
`,
      form: runForm('unicon/tour@v1', [
        declared('input', 'file'),
        declared('route', 'file'),
      ]),
    });
    const { inputs } = await openTask();
    const route = within(inputs).getByRole('group', { name: 'route' });
    await userEvent.click(within(route).getByRole('button', { name: 'Remove part 2' }));
    await save();

    expect(written(sent[0])).toMatchObject({
      inputs: { route: { contestant: { parts: [{ title: 'A' }, { title: 'C' }] } } },
      runs: [
        { input: '1.in', route: 1 },
        { input: '2.in' },
        { input: '3.in', route: 2 },
      ],
      scoring: { groups: { hard: { route: 2 } } },
      checks: [{ submit: { route: ['a.txt', 'c.txt'] } }],
    });
  });

  it('drops the groups’ and checks’ parts of an input no longer the contestant’s', async () => {
    const { sent } = taskBackend({
      content: `name: Tour
workflow: unicon/tour@v1
inputs:
  route: {contestant: {parts: [{title: A}, {title: B}]}}
runs:
  - {input: 1.in, route: 1}
  - {input: 2.in, route: 2}
scoring:
  groups:
    hard: {input: 2.in, route: 2}
checks:
  - submit: {route: [a.txt, b.txt]}
    expect: {score: 1}
`,
      form: runForm('unicon/tour@v1', [
        declared('input', 'file'),
        declared('route', 'file'),
      ]),
    });
    const { inputs } = await openTask();
    await who(inputs, 'route', 'You set one for each run');
    await save();

    expect(written(sent[0])).toMatchObject({
      scoring: { groups: { hard: { input: '2.in' } } },
      checks: [{ submit: {} }],
    });
    expect(written(sent[0])).not.toHaveProperty('scoring.groups.hard.route');
  });

  it('shows a refused save’s errors at the input and the run they name', async () => {
    taskBackend({
      content: `name: Tour
workflow: unicon/tour@v1
inputs:
  best: 1200
  route: {contestant: {parts: [{title: Small grid}, {title: Big grid, max_size: 50MB}]}}
runs:
  - {input: parts/1.in, route: 1}
  - {input: parts/2.in, route: 2}
`,
      form: runForm('unicon/tour@v1', [
        declared('best', 'number'),
        declared('input', 'file'),
        declared('route', 'file'),
      ]),
      answer: () =>
        HttpResponse.json({
          version: '5e6f',
          errors: [
            { path: ['inputs', 'best'], message: 'Not a number.' },
            {
              path: ['runs', 1, 'route'],
              message: "Give the number of one of route's parts, 1 to 2.",
            },
            {
              path: ['runs', 1],
              message:
                'This run is the same as run 1, so the two would share a key. List each run once.',
            },
            {
              path: ['runs', 0, 'input'],
              message: 'There is no such file.',
            },
          ],
          held_back: [],
        }),
    });
    const { inputs } = await openTask();
    fill(fieldIn(inputs, 'best', 'best'), '1300');
    await save();

    const outcome = (await screen.findByText(/Saved as a draft/))
      .parentElement as HTMLElement;
    const errors = within(outcome).getByRole('list', { name: 'Errors' });
    expect(errors).toHaveTextContent('Inputs: best: Not a number.');
    expect(errors).toHaveTextContent(
      "Runs, row 2: route: Give the number of one of route's parts, 1 to 2.",
    );
    expect(errors).toHaveTextContent(
      'Runs, row 2: This run is the same as run 1, so the two would share a key. List each run once.',
    );
    expect(errors).toHaveTextContent('Runs, row 1: input: There is no such file.');
    expect(document.querySelector('[data-field="run-0-input"]')).not.toBeNull();
    expect(document.querySelector('[data-field="run-1-route"]')).not.toBeNull();
    expect(document.querySelector('[data-field="best"]')).not.toBeNull();
  });
});

const ISLANDS = `name: Islands
workflow: unicon/classic@v6
inputs:
  code: {contestant: {label: Solution}}
runs:
  - {input: sample.in}
`;

/** A box like unicon/checked's: what a run reports, and a log written once. */
function checkedBox(
  more: {
    name: string;
    type: string;
    kind: 'number' | 'text';
    once: boolean;
    title?: string;
    outcomes?: Record<string, string>;
  }[] = [],
) {
  return http.get('/api/v1/workflows/:owner/:name/versions/:version/box', () =>
    HttpResponse.json({
      inputs: [],
      newer_version: null,
      description: null,
      outputs: [
        { name: 'fraction', type: 'number', kind: 'number', once: false },
        { name: 'time_ms', type: 'number', kind: 'number', unit: 'ms', once: false },
        ...more,
      ].map((output) => ({
        title: null,
        unit: null,
        better: null,
        at_least: null,
        at_most: null,
        ...output,
      })),
    }),
  );
}

/** The checked workflow with a verdict each run, accepted or wrong_answer. */
function verdictWorkflow() {
  return [
    http.get('/api/v1/workflows/:owner/:name/versions/:version', () =>
      HttpResponse.json(
        versionOf(`${CHECKED_YAML}  verdict: {from: "\${{ steps.check.verdict }}"}\n`),
      ),
    ),
    checkedBox([
      {
        name: 'verdict',
        type: 'outcome',
        kind: 'text',
        once: false,
        outcomes: { accepted: 'green', wrong_answer: 'red' },
      },
    ]),
  ];
}

/** The box for a part of what contestants see, at a moment. */
function cell(part: string, moment: string): HTMLElement {
  return within(screen.getByRole('table', { name: 'What contestants see' })).getByRole(
    'checkbox',
    { name: `${part}, ${moment}` },
  );
}

async function typeLine(name: string, text: string) {
  const line = await screen.findByRole('textbox', { name });
  await userEvent.type(line, text);
}

describe('scoring, checks and what a save answers', { timeout: 60_000 }, () => {
  beforeEach(() => {
    // The formula line measures its text. jsdom's ranges have no client rects.
    Range.prototype.getClientRects = () => {
      const rects = [] as unknown as DOMRectList;
      Object.defineProperty(rects, 'length', { value: 0 });
      rects.item = () => null;
      return rects;
    };
  });

  it('shows an observer the saved value formula without editing or its tray', async () => {
    taskBackend({
      content: `${ISLANDS}scoring:\n  values: {total: 1}\n`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    server.use(...signedInAs('observer', { task: publishedTask }));
    await openTask();
    const scoring = screen.getByRole('region', { name: 'Scoring' });
    const line = await within(scoring).findByRole('textbox', { name: 'total' });
    expect(line).toHaveAttribute('contenteditable', 'false');
    expect(line).toHaveAttribute('aria-readonly', 'true');
    await userEvent.click(line);
    expect(within(scoring).queryByText(/Click a tile to put it in/)).toBeNull();
    expect(within(scoring).queryByRole('button', { name: 'Remove total' })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Save the task' })).toBeNull();
  });

  it('adds a value with a name free among existing values and groups after a removal', async () => {
    taskBackend({
      content: `${ISLANDS}scoring:\n  groups: {value_2: {input: small/1.in}}\n  values: {value_1: 1, value_3: 3}\n`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = screen.getByRole('region', { name: 'Scoring' });
    await waitFor(() =>
      expect(
        within(scoring).getByRole('button', { name: 'Add a value' }),
      ).toBeEnabled(),
    );
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    expect(within(scoring).getByRole('group', { name: 'Value value_4' })).toBeVisible();
    expect(
      within(scoring)
        .getAllByRole('textbox', { name: 'Name' })
        .map((field) => field.getAttribute('value')),
    ).toEqual(['value_1', 'value_3', 'value_4']);
  });

  it('says a submission with no input repeated runs once, on every card that counts its runs', async () => {
    taskBackend({
      content: `name: Islands
workflow: unicon/classic@v6
inputs:
  code: {contestant: {label: Solution}}
  input: sample.in
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    expect(screen.getByRole('region', { name: 'Runs' })).toHaveTextContent(
      'A submission runs once, since nothing changes from run to run.',
    );
    const scoring = screen.getByRole('region', { name: 'Scoring' });
    const gives = await within(scoring).findByRole('table', {
      name: 'A sample result',
    });
    expect(scoring).not.toHaveTextContent('No runs yet');
    expect(scoring).not.toHaveTextContent('Every run also gives');
    expect(
      within(within(scoring).getByRole('list', { name: 'What a value can also read' }))
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual([
      'seconds_late: How many seconds after the due time it came in',
      'seconds: How many seconds after the contest started it came in',
      'compiled: 1 when it compiled, else 0',
    ]);
    expect(within(gives).getByRole('row', { name: /^The one run/ })).toBeVisible();
    const groups = within(scoring).getByRole('table', { name: 'Groups' });
    expect(within(groups).getByRole('row', { name: /^The one run/ })).toBeVisible();
    expect(within(groups).getByLabelText('The one run in all')).toHaveTextContent('✓');
    expect(groups.querySelector('tfoot')).toHaveTextContent('1 run');
    expect(groups.querySelector('tfoot')).not.toHaveTextContent('1 runs');
    expect(
      await within(scoring).findByRole('button', { name: 'Runs 1 run' }),
    ).toBeVisible();
  });

  it('says what a run gives beyond the table, by its title', async () => {
    taskBackend({
      content: `name: Islands
workflow: unicon/classic@v6
inputs:
  code: {contestant: {label: Solution}}
  input: sample.in
runs:
  - {seed: 1}
  - {seed: 2}
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
        declared('seed', 'number', { title: 'Random seed' }),
      ]),
    });
    await openTask();
    const scoring = screen.getByRole('region', { name: 'Scoring' });
    const line = await within(scoring).findByText(/^Every run also gives/);
    expect(line).toHaveTextContent('Every run also gives Random seed.');
  });

  it('uses the workflow box’s output types for the runs table', async () => {
    taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    server.use(
      http.get('/api/v1/workflows/:owner/:name/versions/:version', () =>
        HttpResponse.json(
          versionOf(
            CHECKED_YAML +
              '  log: {from: "${{ steps.run.log }}", title: Compile log}\n',
          ),
        ),
      ),
      http.get('/api/v1/workflows/:owner/:name/versions/:version/box', () =>
        HttpResponse.json({
          inputs: [],
          newer_version: null,
          description: null,
          outputs: [
            {
              name: 'log',
              type: 'file',
              kind: 'text',
              title: 'Compile log',
              unit: null,
              better: null,
              at_least: null,
              at_most: null,
            },
          ],
        }),
      ),
    );
    await openTask();
    const runs = await screen.findByRole('table', {
      name: 'A sample result',
    });
    await waitFor(() =>
      expect(
        within(runs).getByRole('columnheader', { name: /Compile log/ }),
      ).toHaveTextContent('text'),
    );
  });

  it('keeps Result open with its parts and gives each part the grid shows one row', async () => {
    taskBackend({
      content: `${ISLANDS}scoring:
  groups: {samples: {input: sample.in}}
  values: {total: 1, foot: 2}
  show:
    always:
      values: [total]
      runs: [{of: samples, fields: [fraction]}]
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    server.use(
      checkedBox([
        { name: 'log', type: 'file', kind: 'text', once: true, title: 'Compile log' },
      ]),
    );
    await openTask();
    const result = await screen.findByRole('list', { name: 'Result' });
    expect(result).toHaveTextContent('Values');
    expect(result).toHaveTextContent('total');
    expect(within(result).getByText('foot')).toBeVisible();
    expect(result).toHaveTextContent(
      'Organisers and leaderboards can still read parts marked Not shown.',
    );
    expect(result).toHaveTextContent('samples');
    const detail = result.querySelector('[class*="resultDetail"]');
    if (detail === null) throw new Error('A group has report details.');
    expect(fireEvent.keyDown(detail, { key: ' ' })).toBe(true);
    expect(result).toHaveTextContent('Once outputs');
    await waitFor(() => expect(result).toHaveTextContent('Compile log'));

    const grid = screen.getByRole('table', { name: 'What contestants see' });
    for (const part of ['total', 'foot', 'log', 'compiled', 'input', 'fraction']) {
      expect(grid.querySelectorAll(`[data-show-part="${part}"]`)).toHaveLength(1);
    }
    expect(cell('total', 'Always')).toBeChecked();
    expect(cell('total', 'After the deadline')).toBeChecked();
    expect(cell('total', 'After the deadline')).toBeDisabled();
    expect(cell('foot', 'Always')).not.toBeChecked();
    expect(cell('fraction of samples', 'Always')).toBeChecked();
    expect(cell('time_ms (ms) of samples', 'Always')).not.toBeChecked();
    expect(
      within(grid).getByRole('rowgroup', { name: 'Runs: samples' }),
    ).toHaveTextContent('time_ms (ms)');
  });

  it('saves islands with its text value first_failed and a check', async () => {
    const { sent } = taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    const text = 'if(sum(all.fraction) == 0, "none", "some")';
    server.use(
      formulaChecks({
        [text]: {
          kind: 'text',
          kinds: { first_failed: 'text', value_1: 'text' },
          tree: {
            block: 'if',
            test: {
              block: 'eq',
              of: [
                {
                  block: 'sum',
                  over: { runs: 'all' },
                  of: { run: ['all', 'fraction'] },
                },
                0,
              ],
            },
            then: { text: 'none' },
            else: { text: 'some' },
          },
        },
      }),
    );
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    await typeLine('value_1', text);
    fill(within(scoring).getByRole('textbox', { name: 'Name' }), 'first_failed');
    fireEvent.blur(within(scoring).getByRole('textbox', { name: 'Name' }));

    const checks = screen.getByRole('region', { name: 'Checks' });
    await userEvent.click(within(checks).getByRole('button', { name: 'Add a check' }));
    await userEvent.upload(
      within(checks).getByLabelText('Solution: choose its file'),
      new File(['print(1)\n'], 'solution.py'),
    );
    expect(await within(checks).findByText('solution.py, 9 B')).toBeVisible();
    await userEvent.click(
      within(checks).getByRole('button', { name: 'Add a value it should get' }),
    );
    await userEvent.selectOptions(
      within(checks).getByRole('combobox', { name: 'Value' }),
      'first_failed',
    );
    fill(within(checks).getByRole('textbox', { name: 'Should be' }), 'none');
    await save();

    expect(written(sent[0])).toMatchObject({
      scoring: {
        values: {
          first_failed: {
            block: 'if',
            test: {
              block: 'eq',
              of: [
                {
                  block: 'sum',
                  over: { runs: 'all' },
                  of: { run: ['all', 'fraction'] },
                },
                0,
              ],
            },
            then: { text: 'none' },
            else: { text: 'some' },
          },
        },
      },
      checks: [
        {
          submit: { code: 'checks/1/code/solution.py' },
          expect: { first_failed: 'none' },
        },
      ],
    });
    expect(sent[0]?.changes.map((change) => change.path)).toContain(
      'checks/1/code/solution.py',
    );
  });

  it('starts each value a check should get on one not yet used', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:\n  values: {score: 1, bonus: 2}\n`,
      form: runForm('unicon/classic@v6', [declared('code', 'file')]),
    });
    await openTask();
    const checks = await screen.findByRole('region', { name: 'Checks' });
    await userEvent.click(within(checks).getByRole('button', { name: 'Add a check' }));
    const add = within(checks).getByRole('button', {
      name: 'Add a value it should get',
    });
    await userEvent.click(add);
    fill(within(checks).getByRole('textbox', { name: 'Should be' }), '100');
    await userEvent.click(add);
    const second = nth(
      within(checks).getAllByRole('textbox', { name: 'Should be' }),
      1,
    );
    fill(second, '2');
    expect(add).toBeDisabled();
    await save();

    expect(written(sent[0])['checks']).toEqual([
      { submit: {}, expect: { score: 100, bonus: 2 } },
    ]);
  });

  it('renames a value in the checks that expect it', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:\n  values: {points: 1}\nchecks:\n  - {submit: {}, expect: {points: 100}}\n`,
      form: runForm('unicon/classic@v6', [declared('code', 'file')]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await waitFor(() =>
      expect(
        within(scoring).getByRole('button', { name: 'Add a value' }),
      ).toBeEnabled(),
    );
    const name = within(scoring).getByRole('textbox', { name: 'Name' });
    fill(name, 'score');
    fireEvent.blur(name);
    await save();

    expect(written(sent[0])['checks']).toEqual([
      { submit: {}, expect: { score: 100 } },
    ]);
  });

  it('takes a removed value out of the checks that expect it, never the one whose name was typed', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:\n  values: {points: 1, bonus: 2}\nchecks:\n  - {submit: {}, expect: {points: 1, bonus: 2}}\n`,
      form: runForm('unicon/classic@v6', [declared('code', 'file')]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await waitFor(() =>
      expect(
        within(scoring).getByRole('button', { name: 'Add a value' }),
      ).toBeEnabled(),
    );
    const bonus = within(scoring).getByRole('group', { name: 'Value bonus' });
    const name = within(bonus).getByRole('textbox', { name: 'Name' });
    fill(name, 'points');
    fireEvent.blur(name);
    await userEvent.click(within(bonus).getByRole('button', { name: 'Remove points' }));
    await save();

    expect(written(sent[0])['checks']).toEqual([{ submit: {}, expect: { points: 1 } }]);
  });

  it('sends no file of a check removed before the save', async () => {
    const { sent } = taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const checks = await screen.findByRole('region', { name: 'Checks' });
    await userEvent.click(within(checks).getByRole('button', { name: 'Add a check' }));
    await userEvent.upload(
      within(checks).getByLabelText('Solution: choose its file'),
      new File(['print(1)\n'], 'solution.py'),
    );
    await within(checks).findByText('solution.py, 9 B');
    await userEvent.click(
      within(checks).getByRole('button', { name: 'Remove this check' }),
    );
    fill(
      within(screen.getByRole('region', { name: 'Submissions' })).getByLabelText(
        'Most submissions',
      ),
      '20',
    );
    await save();
    expect((await waitForSave(sent)).changes).toEqual([]);
  });

  it('checks a line once it pauses, with the values beside it, and underlines what the server finds where it is', async () => {
    const asked: CheckFormula[] = [];
    server.use(
      formulaChecks(
        {
          'total + nope': {
            tree: null,
            problems: [{ at: [8, 12], text: 'There is no value nope.' }],
          },
        },
        asked,
      ),
    );
    taskBackend({
      content: `${ISLANDS}scoring:\n  values: {total: 1}\n`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    await typeLine('value_2', 'total + nope');
    const line = screen.getByRole('textbox', { name: 'value_2' });

    await waitFor(() =>
      expect(line.querySelector('.cm-lintRange-error')).toHaveTextContent(/^nope$/),
    );
    const sent = asked.filter((body) => body.task?.value === 'value_2');
    // Sent once it paused, not as it was typed.
    expect(sent.map((body) => body.text)).toEqual(['total + nope']);
    expect(sent[0]).toMatchObject({ where: 'task', task: { values: { total: 1 } } });
  });

  it('shows a stored value by the server’s line for it', async () => {
    taskBackend({
      content: `${ISLANDS}scoring:\n  values:\n    total: {block: add, of: [1, 2]}\n`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
      lines: { total: '(1 + 2)' },
    });
    await openTask();

    const line = await screen.findByRole('textbox', { name: 'total' });
    expect(line).toHaveTextContent(/^\(1 \+ 2\)$/);
  });

  it('holds the save back in the server’s words while an edited line does not read, so what was typed is kept', async () => {
    server.use(
      formulaChecks({
        'max(': {
          tree: null,
          problems: [{ at: [4, 4], text: 'Something goes here.' }],
        },
        'max(1)': { tree: { block: 'max', of: [1] } },
      }),
    );
    const { sent } = taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
      answer: () =>
        HttpResponse.json({
          version: '5e6f',
          errors: [
            { path: ['scoring', 'values', 'value_1'], message: 'This is refused.' },
          ],
          held_back: [],
        }),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    await typeLine('value_1', 'max(');
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    expect(
      await within(bar).findByText(
        'Fix before saving: The formula of “value_1” cannot be read: Something goes here.',
      ),
    ).toBeVisible();
    expect(within(bar).queryByText('Checking formulas…')).toBeNull();
    expect(within(bar).getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(sent).toHaveLength(0);
    expect(screen.getByRole('textbox', { name: 'value_1' })).toHaveTextContent(
      /^max\($/,
    );

    await typeLine('value_1', '{End}1)');
    await save();
    await expect.poll(() => sent.length).toBe(1);
    expect(written(sent[0])['scoring']).toEqual({
      values: { value_1: { block: 'max', of: [1] } },
    });
    const now = await screen.findByRole('region', { name: 'Scoring' });
    expect(
      within(within(now).getByRole('group', { name: 'Value value_1' })).getByText(
        'This is refused.',
      ),
    ).toBeVisible();
  });

  it('takes the server’s tree for an edited line again once the names around it change', async () => {
    const text = 'sum(group_1.score)';
    const grouped = {
      block: 'sum',
      over: { runs: 'group_1' },
      of: { run: ['group_1', 'score'] },
    };
    const loose = { block: 'sum', of: { value: 'group_1' } };
    server.use(
      http.post('/api/v1/formulas/check', async ({ request }) => {
        const body = (await request.json()) as CheckFormula;
        if (body.text !== text) return HttpResponse.json(answerFor(body));
        return HttpResponse.json(
          answerFor(
            body,
            body.task?.groups?.includes('group_1') === true
              ? { tree: grouped }
              : {
                  tree: loose,
                  problems: [{ at: [4, 11], text: 'There is no group_1.' }],
                },
          ),
        );
      }),
    );
    const { sent } = taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    await typeLine('value_1', text);
    const line = screen.getByRole('textbox', { name: 'value_1' });
    await waitFor(() =>
      expect(line.querySelector('.cm-lintRange-error')).toHaveTextContent(/^group_1$/),
    );
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a group' }));
    await waitFor(() => expect(line.querySelector('.cm-lintRange-error')).toBeNull());
    await save();

    await expect.poll(() => sent.length).toBe(1);
    expect(written(sent[0])['scoring']).toMatchObject({ values: { value_1: grouped } });
  });

  it('says a failed check on its line and lets it be asked again, rather than checking for ever', async () => {
    let up = false;
    server.use(
      http.post('/api/v1/formulas/check', async ({ request }) => {
        const body = (await request.json()) as CheckFormula;
        if (!up && body.text === 'total')
          return problem(503, 'unavailable', {
            detail: 'The server is not answering.',
          });
        return HttpResponse.json(answerFor(body));
      }),
    );
    const { sent } = taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    await typeLine('value_1', 'total');
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    expect(
      await within(bar).findByText(
        'Fix before saving: The formula of “value_1” could not be checked: The server is not answering. Check it again on its line.',
      ),
    ).toBeVisible();
    expect(within(bar).queryByText('Checking formulas…')).toBeNull();
    expect(within(bar).getByRole('button', { name: 'Save' })).toBeDisabled();
    const value = within(scoring).getByRole('group', { name: 'Value value_1' });
    expect(within(value).getByRole('alert')).toHaveTextContent(
      'The check of this line failed: The server is not answering.',
    );

    up = true;
    await userEvent.click(within(value).getByRole('button', { name: 'Check again' }));
    await save();
    await expect.poll(() => sent.length).toBe(1);
    expect(written(sent[0])['scoring']).toEqual({
      values: { value_1: { value: 'total' } },
    });
  });

  it('reads an outcome as its word, and offers a check only the listed words', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:
  values:
    first_verdict: {run: [{block: first, from: {runs: all}}, verdict]}
    first_accepted: {block: eq, of: [{value: first_verdict}, {text: accepted}]}
`,
      form: {
        ...runForm('unicon/classic@v6', [declared('code', 'file')]),
        value_words: { first_verdict: ['accepted', 'wrong_answer'] },
      },
    });
    server.use(...verdictWorkflow());
    await openTask();
    const checks = await screen.findByRole('region', { name: 'Checks' });
    await userEvent.click(within(checks).getByRole('button', { name: 'Add a check' }));
    await userEvent.upload(
      within(checks).getByLabelText('Solution: choose its file'),
      new File(['print(1)\n'], 'solution.py'),
    );
    expect(await within(checks).findByText('solution.py, 9 B')).toBeVisible();
    await userEvent.click(
      within(checks).getByRole('button', { name: 'Add a value it should get' }),
    );
    await userEvent.selectOptions(
      within(checks).getByRole('combobox', { name: 'Value' }),
      'first_verdict',
    );
    const words = within(checks).getByRole('combobox', { name: 'Should be' });
    expect(
      within(words)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['Not set', 'accepted', 'wrong_answer']);
    await userEvent.selectOptions(words, 'wrong_answer');
    await save();

    expect(written(sent[0])).toMatchObject({
      checks: [
        {
          submit: { code: 'checks/1/code/solution.py' },
          expect: { first_verdict: 'wrong_answer' },
        },
      ],
    });
  });

  it('expects each value once in a check, and lets one go', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:
  values:
    points: 1
    extra: 2
checks:
- submit: {code: checks/a.py}
  expect: {points: 1}
`,
      form: runForm('unicon/classic@v6', [declared('code', 'file')]),
    });
    server.use(...verdictWorkflow());
    await openTask();
    const checks = await screen.findByRole('region', { name: 'Checks' });
    const names = () =>
      within(checks)
        .getAllByRole('combobox', { name: 'Value' })
        .map((box) => [
          (box as HTMLSelectElement).value,
          within(box)
            .getAllByRole('option')
            .map((option) => option.textContent),
        ]);
    expect(names()).toEqual([['points', ['points', 'extra']]]);

    const add = within(checks).getByRole('button', {
      name: 'Add a value it should get',
    });
    await userEvent.click(add);
    expect(names()).toEqual([
      ['points', ['points']],
      ['extra', ['extra']],
    ]);
    expect(add).toBeDisabled();
    fill(nth(within(checks).getAllByRole('textbox', { name: 'Should be' }), 1), '2');

    await userEvent.click(
      within(checks).getByRole('button', { name: 'Remove points from this check' }),
    );
    expect(names()).toEqual([['extra', ['points', 'extra']]]);
    await save();
    expect(written(sent[0])).toMatchObject({ checks: [{ expect: { extra: 2 } }] });
  });

  it('still shows a check’s word when its value changes to one that does not list it', async () => {
    taskBackend({
      content: `${ISLANDS}scoring:
  values:
    first_verdict: {run: [{block: first, from: {runs: all}}, verdict]}
    first_accepted: {block: eq, of: [{value: first_verdict}, {text: accepted}]}
`,
      form: {
        ...runForm('unicon/classic@v6', [declared('code', 'file')]),
        value_words: { first_verdict: ['accepted', 'wrong_answer'] },
      },
    });
    server.use(...verdictWorkflow());
    await openTask();
    const checks = await screen.findByRole('region', { name: 'Checks' });
    await userEvent.click(within(checks).getByRole('button', { name: 'Add a check' }));
    await userEvent.click(
      within(checks).getByRole('button', { name: 'Add a value it should get' }),
    );
    await userEvent.selectOptions(
      within(checks).getByRole('combobox', { name: 'Value' }),
      'first_accepted',
    );
    fill(within(checks).getByRole('textbox', { name: 'Should be' }), 'stopped');
    await userEvent.selectOptions(
      within(checks).getByRole('combobox', { name: 'Value' }),
      'first_verdict',
    );

    const words = within(checks).getByRole('combobox', { name: 'Should be' });
    expect(words).toHaveDisplayValue('stopped');
    expect(
      within(words)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['Not set', 'stopped', 'accepted', 'wrong_answer']);
  });

  it('drops a removed part from show, moves a renamed group, and turns off a name no part has', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:
  groups:
    samples: {input: sample.in}
    big: {input: sample.in}
  values:
    total: {block: sum, over: {runs: all}, of: {run: [all, fraction]}}
    extra: 1
  show:
    always:
      values: [total, extra, gone]
      runs: [{of: samples, fields: [time_ms]}, {of: big, fields: [fraction]}]
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    expect(scoring.querySelector('[data-show-part="gone"]')).toHaveTextContent('gone');
    await userEvent.click(cell('gone', 'Always'));
    const samples = within(scoring).getByRole('textbox', { name: 'Name of samples' });
    fill(samples, 'tests');
    fireEvent.blur(samples);
    await userEvent.click(
      within(scoring).getByRole('button', { name: 'Remove group big' }),
    );
    await userEvent.click(
      within(scoring).getByRole('button', { name: 'Remove extra' }),
    );
    await save();

    const file = written(sent[0]);
    expect(file).toMatchObject({
      scoring: {
        groups: { tests: { input: 'sample.in' } },
        show: {
          always: { values: ['total'], runs: [{ of: 'tests', fields: ['time_ms'] }] },
        },
      },
    });
    expect(JSON.stringify(file)).not.toMatch(/extra|big|gone|samples/);
  });

  it('lists a name shown in the wrong section where the file has it, to turn off', async () => {
    taskBackend({
      content: `${ISLANDS}scoring:
  groups: {samples: {input: sample.in}}
  values: {total: 1}
  show:
    always:
      outputs: [time_ms]
      inputs: [input]
      runs: [{of: samples, fields: [total, gone]}]
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    server.use(checkedBox());
    await openTask();
    const grid = await screen.findByRole('table', { name: 'What contestants see' });
    const row = (section: string, name: string) =>
      within(grid)
        .getAllByRole('rowgroup')
        .find((group) => group.textContent.startsWith(section))
        ?.querySelector(`[data-show-part="${name}"]`);
    await waitFor(() =>
      expect(row('Once outputs', 'time_ms')).toHaveTextContent('time_ms'),
    );
    expect(row('Shared inputs', 'input')).toHaveTextContent('input');
    const entry = within(grid).getByRole('rowgroup', { name: 'Runs: samples' });
    expect(entry.querySelector('[data-show-part="total"]')).toHaveTextContent('total');
    expect(entry.querySelector('[data-show-part="gone"]')).toHaveTextContent('gone');
  });

  it('greys the later moments under Always only, and keeps one moment for each name', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:
  values: {total: 1, foot: 2}
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    await screen.findByRole('table', { name: 'What contestants see' });
    await userEvent.click(cell('total', 'After the deadline'));
    expect(cell('total', 'After release')).toBeEnabled();
    expect(cell('total', 'Always')).toBeEnabled();
    await userEvent.click(cell('total', 'After release'));
    expect(cell('total', 'After the deadline')).toBeEnabled();
    expect(cell('total', 'After the deadline')).not.toBeChecked();
    expect(cell('total', 'After release')).toBeChecked();

    await userEvent.click(cell('foot', 'Always'));
    for (const later of ['After the deadline', 'After release']) {
      expect(cell('foot', later)).toBeChecked();
      expect(cell('foot', later)).toBeDisabled();
    }
    await save();
    expect(written(sent[0])).toMatchObject({
      scoring: {
        show: {
          always: { values: ['foot'] },
          after_release: { values: ['total'] },
        },
      },
    });
  });

  it('turns a part on and off again with nothing to save, and adds the runs of a group picked', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:
  groups: {samples: {input: sample.in}}
  values: {total: 1}
  show:
    always:
      values: [total]
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    server.use(checkedBox());
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(cell('total', 'Always'));
    expect(screen.getByRole('region', { name: 'Save the task' })).toBeVisible();
    await userEvent.click(cell('total', 'Always'));
    expect(screen.queryByRole('region', { name: 'Save the task' })).toBeNull();

    expect(scoring).toHaveTextContent('No runs are shown.');
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add runs' }));
    const entry = within(scoring).getByRole('rowgroup', {
      name: 'Runs: all, every run',
    });
    await userEvent.selectOptions(
      within(entry).getByRole('combobox', { name: 'Runs of' }),
      'samples',
    );
    await userEvent.click(cell('fraction of samples', 'After the deadline'));
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add runs' }));
    await userEvent.click(cell('time_ms (ms) of all', 'After release'));
    await save();
    expect(written(sent[0])).toMatchObject({
      scoring: {
        show: {
          always: { values: ['total'] },
          after_deadline: { runs: [{ of: 'samples', fields: ['fraction'] }] },
          after_release: { runs: [{ of: 'all', fields: ['time_ms'] }] },
        },
      },
    });
  });

  it('drops runs added with nothing on once their group is removed, and keeps runs of a group the file names but lacks', async () => {
    taskBackend({
      content: `${ISLANDS}scoring:
  groups: {samples: {input: sample.in}}
  values: {total: 1}
  show:
    always:
      values: [total]
      runs: [{of: gone, fields: [time_ms]}]
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    expect(within(scoring).getByRole('rowgroup', { name: 'Runs: gone' })).toBeVisible();

    await userEvent.click(within(scoring).getByRole('button', { name: 'Add runs' }));
    await userEvent.selectOptions(
      within(
        within(scoring).getByRole('rowgroup', { name: 'Runs: all, every run' }),
      ).getByRole('combobox', { name: 'Runs of' }),
      'samples',
    );
    expect(
      within(scoring).getByRole('rowgroup', { name: 'Runs: samples' }),
    ).toBeVisible();
    await userEvent.click(
      within(scoring).getByRole('button', { name: 'Remove group samples' }),
    );
    expect(
      within(scoring).queryByRole('rowgroup', { name: 'Runs: samples' }),
    ).toBeNull();
  });

  it('holds the save back while two groups have one name, saying so on the bar', async () => {
    taskBackend({
      content: `${ISLANDS}scoring:\n  groups:\n    small: {input: sample.in}\n    big: {input: sample.in}\n`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    const big = within(scoring).getByRole('textbox', { name: 'Name of big' });
    fill(big, 'small');
    fireEvent.blur(big);

    const bar = await screen.findByRole('region', { name: 'Save the task' });
    await waitFor(() =>
      expect(bar).toHaveTextContent(
        'Fix before saving: Two groups are called “small”. Give each its own name.',
      ),
    );
    expect(within(bar).getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(within(scoring).queryByText(/Two groups/)).toBeNull();
  });

  it('moves a renamed group’s runs once its name is done, past a value’s name typed on the way', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:
  groups:
    samples: {input: sample.in}
  values:
    total: {block: sum, over: {runs: all}, of: {run: [all, fraction]}}
  show:
    always:
      values: [total]
    after_deadline:
      runs: [{of: samples, fields: [time_ms]}]
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    const name = within(scoring).getByRole('textbox', { name: 'Name of samples' });
    for (const typed of ['tot', 'total', 'totals']) fill(name, typed);
    fireEvent.blur(name);
    await save();

    expect(written(sent[0])).toMatchObject({
      scoring: {
        show: {
          always: { values: ['total'] },
          after_deadline: { runs: [{ of: 'totals', fields: ['time_ms'] }] },
        },
      },
    });
  });

  it('reads each input set for each run as a column of its run, a number or text as declared', async () => {
    const { sent } = taskBackend({
      content: `name: Seeds
workflow: unicon/classic@v6
inputs:
  code: {contestant: {label: Solution}}
runs:
  - {seed: 1, name: small}
  - {seed: 2, name: big}
scoring:
  values:
    top: {block: max, over: {runs: all}, of: {run: [all, seed]}}
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('seed', 'number'),
        declared('name', 'text'),
      ]),
    });
    const text = 'otherwise(first(all, all.seed > 1).name, "none")';
    const asked: CheckFormula[] = [];
    server.use(
      formulaChecks(
        { [text]: { kind: 'text', tree: { block: 'otherwise', of: [] } } },
        asked,
      ),
    );
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    await typeLine('value_2', text);
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    await waitFor(() => {
      expect(within(bar).getByRole('button', { name: 'Save' })).toBeEnabled();
    });
    await save();
    expect(written(await waitForSave(sent))).toMatchObject({
      scoring: {
        values: {
          top: { block: 'max', of: { run: ['all', 'seed'] } },
          value_2: { block: 'otherwise' },
        },
      },
    });
    // The line was checked with each input set for each run as a column of its
    // run, as declared, and the values each run gives it.
    expect(asked.find((body) => body.text === text)?.task).toMatchObject({
      value: 'value_2',
      columns: { seed: 'number', name: 'text' },
      keys: { seed: [1, 2], name: ['small', 'big'] },
    });
  });

  it('leaves a stored value whose line does not read back to it to the server, not blocking the save', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:
  values:
    odd: {block: max, of: [1, 2], colour: red}
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    await typeLine('value_2', '1');
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    await waitFor(() => {
      expect(within(bar).getByRole('button', { name: 'Save' })).toBeEnabled();
    });
    await save();
    expect(written(await waitForSave(sent))).toMatchObject({
      scoring: { values: { odd: { block: 'max', of: [1, 2], colour: 'red' } } },
    });
  });

  it('says Not shown for a part contestants never see, and when it compiled is shown the same way in the grid and the result', async () => {
    taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    await screen.findByRole('table', { name: 'What contestants see' });
    expect(cell('Whether it compiled', 'Always')).not.toBeChecked();
    const result = await screen.findByRole('list', { name: 'Result' });
    const fact = () =>
      within(result)
        .getAllByRole('listitem')
        .find((item) => item.textContent.startsWith('Whether it compiled'));
    expect(fact()).toHaveTextContent('Whether it compiledNot shown');
    await userEvent.click(cell('Whether it compiled', 'After release'));
    expect(fact()).toHaveTextContent('Whether it compiledAfter release');
    await userEvent.click(cell('Whether it compiled', 'After the deadline'));
    expect(fact()).toHaveTextContent('Whether it compiledAfter the deadline');
    await userEvent.click(cell('Whether it compiled', 'Always'));
    expect(fact()).toHaveTextContent('Whether it compiledAlways');
  });

  it('heads the result’s groups Groups, and leaves out a heading with nothing under it', async () => {
    taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const result = await screen.findByRole('list', { name: 'Result' });
    const lines = within(result)
      .getAllByRole('listitem')
      .map((item) => item.textContent);
    expect(lines).toContain('GroupsKindShown');
    expect(lines).toContain('Once outputs');
    expect(lines.some((line) => line.startsWith('Values'))).toBe(false);
    expect(lines.some((line) => line.startsWith('Runs'))).toBe(false);
    expect(lines.some((line) => line.startsWith('Shared inputs'))).toBe(false);
  });

  it('offers the settings every run shares, what is given once and what each run gives', async () => {
    taskBackend({
      content: `${ISLANDS.replace(
        '  code: {contestant: {label: Solution}}\n',
        '  code: {contestant: {label: Solution}}\n  time_limit: 2\n  token: judge-token\n',
      )}scoring:
  groups: {samples: {input: sample.in}}
  show:
    always:
      runs: [{of: samples, fields: [verdict]}]
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
        declared('time_limit', 'number', { title: 'Time limit' }),
        declared('token', 'text'),
      ]),
    });
    server.use(
      checkedBox([
        { name: 'log', type: 'file', kind: 'text', once: true, title: 'Compile log' },
        { name: 'lines', type: 'number', kind: 'number', once: true },
        { name: 'verdict', type: 'text', kind: 'text', once: false },
      ]),
    );
    await openTask();
    const grid = await screen.findByRole('table', { name: 'What contestants see' });
    await waitFor(() =>
      expect(grid.querySelector('[data-show-part="lines"]')).not.toBeNull(),
    );
    const rows = (section: string) =>
      [...within(grid).getAllByRole('rowgroup')]
        .find((group) => group.textContent.startsWith(section))
        ?.querySelectorAll('[data-show-part]');
    const names = (section: string) =>
      [...(rows(section) ?? [])].map((row) => row.getAttribute('data-show-part'));
    expect(names('Shared inputs')).toEqual(['time_limit', 'token']);
    expect(names('Once outputs')).toEqual(['log', 'lines', 'compiled']);
    const entry = within(grid).getByRole('rowgroup', { name: 'Runs: samples' });
    expect(
      [...entry.querySelectorAll('[data-show-part]')].map((row) =>
        row.getAttribute('data-show-part'),
      ),
    ).toEqual(['input', 'fraction', 'time_ms', 'verdict']);
    expect(cell('Time limit', 'Always')).toBeEnabled();
    expect(grid.querySelector('[data-show-part="code"]')).toBeNull();
  });

  it('sends a setting and a file to show, and shows the server’s word on each row', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS.replace(
        '  code: {contestant: {label: Solution}}\n',
        '  code: {contestant: {label: Solution}}\n  token: judge-token\n',
      )}scoring:
  groups: {samples: {input: sample.in}}
  show:
    always:
      runs: [{of: samples, fields: [verdict]}]
`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
        declared('token', 'text'),
      ]),
      answer: () =>
        problem(422, 'invalid_definition', {
          errors: [
            {
              path: ['scoring', 'show', 'always', 'inputs', 0],
              message: 'The server’s word on token.',
            },
            {
              path: ['scoring', 'show', 'always', 'outputs', 0],
              message: 'log is a file, and show shows numbers and text. Remove it.',
            },
            {
              path: ['scoring', 'show', 'always', 'runs', 0, 'fields', 0],
              message: 'The server’s word on verdict.',
            },
          ],
        }),
    });
    server.use(
      checkedBox([
        { name: 'log', type: 'file', kind: 'text', once: true, title: 'Compile log' },
        { name: 'verdict', type: 'text', kind: 'text', once: false },
      ]),
    );
    await openTask();
    const grid = await screen.findByRole('table', { name: 'What contestants see' });
    await waitFor(() => expect(cell('Compile log', 'Always')).toBeEnabled());
    await userEvent.click(cell('token', 'Always'));
    await userEvent.click(cell('Compile log', 'Always'));
    await save();

    await expect.poll(() => sent.length).toBe(1);
    expect(written(sent[0])['scoring']).toMatchObject({
      show: {
        always: {
          inputs: ['token'],
          outputs: ['log'],
          runs: [{ of: 'samples', fields: ['verdict'] }],
        },
      },
    });
    await waitFor(() =>
      expect(grid.querySelector('[data-show-part="token"]')).toHaveTextContent(
        'The server’s word on token.',
      ),
    );
    expect(grid.querySelector('[data-show-part="log"]')).toHaveTextContent(
      'log is a file, and show shows numbers and text. Remove it.',
    );
    const entry = within(grid).getByRole('rowgroup', { name: 'Runs: samples' });
    expect(entry.querySelector('[data-show-part="verdict"]')).toHaveTextContent(
      'The server’s word on verdict.',
    );
    expect(entry.querySelector('[data-show-part="fraction"]')).not.toHaveTextContent(
      'The server’s word',
    );
  });

  it('leaves a badly written value name, and a loop, to the save', async () => {
    const { sent } = taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    const names = within(scoring).getAllByRole('textbox', { name: 'Name' });
    fill(nth(names, 0), 'Left');
    fill(nth(names, 1), 'right');
    await typeLine('Left', 'right');
    await typeLine('right', 'Left');
    await save();

    const { scoring: saved } = written(sent[0]) as { scoring: { values: object } };
    expect(saved.values).toEqual({
      Left: { value: 'right' },
      right: { value: 'Left' },
    });
  });

  it('holds back a save while two values share a name, which the request holds once', async () => {
    const { sent } = taskBackend({
      content: `${ISLANDS}scoring:\n  values: {total: 1}\n`,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await waitFor(() =>
      expect(
        within(scoring).getByRole('button', { name: 'Add a value' }),
      ).toBeEnabled(),
    );
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    const added = nth(within(scoring).getAllByRole('textbox', { name: 'Name' }), 1);
    fill(added, 'total');

    const bar = await screen.findByRole('region', { name: 'Save the task' });
    expect(
      await within(bar).findByText(
        /Two values are called “total”\. Give each its own name\./,
      ),
    ).toBeVisible();
    expect(within(bar).getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(sent).toHaveLength(0);
  });

  it('sends a group that picks nothing and a value with no name, and shows the server’s word on each', async () => {
    const { sent } = taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
      answer: () =>
        HttpResponse.json({
          version: '5e6f',
          errors: [
            {
              path: ['scoring', 'groups', 'group_1'],
              message: 'Pick the group’s runs by at least one repeated input.',
            },
            { path: ['scoring', 'values', ''], message: 'Give the value a name.' },
          ],
          held_back: [],
        }),
    });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a group' }));
    await waitFor(() =>
      expect(
        within(scoring).getByRole('button', { name: 'Add a value' }),
      ).toBeEnabled(),
    );
    await userEvent.click(within(scoring).getByRole('button', { name: 'Add a value' }));
    await typeLine('value_1', '1');
    fill(within(scoring).getByRole('textbox', { name: 'Name' }), '');
    await save();

    await expect.poll(() => sent.length).toBe(1);
    expect(written(sent[0])['scoring']).toEqual({
      groups: { group_1: {} },
      values: { '': 1 },
    });
    const now = await screen.findByRole('region', { name: 'Scoring' });
    expect(
      await within(now).findByText(
        'Pick the group’s runs by at least one repeated input.',
      ),
    ).toBeVisible();
    expect(
      within(within(now).getByRole('group', { name: 'Value' })).getByText(
        'Give the value a name.',
      ),
    ).toBeVisible();
  });

  it('warns on each part the server says the draft hides of what contestants are shown', async () => {
    taskBackend({
      content:
        'name: Islands\nworkflow: unicon/classic@v6\nscoring:\n  values: {total: 1}\n  show:\n    always:\n      values: [total]\n      outputs: [compiled]\n',
      form: runForm('unicon/classic@v6', [declared('code', 'file')]),
    });
    const asked: unknown[] = [];
    server.use(
      http.post(`${TASK_API}/show-hidden`, async ({ request }) => {
        const { show } = (await request.json()) as { show: Record<string, unknown> };
        asked.push(show);
        const moved = JSON.stringify(show).includes('after_release');
        return HttpResponse.json({
          values: [],
          inputs: [],
          outputs: moved ? ['compiled'] : [],
          runs: moved ? ['verdict'] : [],
        });
      }),
    );
    await openTask();
    const grid = await screen.findByRole('table', { name: 'What contestants see' });
    const seen = 'Contestants may have seen this. The save asks before hiding it.';
    expect(grid).not.toHaveTextContent(seen);
    await userEvent.click(cell('Whether it compiled', 'Always'));
    await userEvent.click(cell('Whether it compiled', 'After release'));
    await waitFor(() =>
      expect(grid.querySelector('[data-show-part="compiled"]')).toHaveTextContent(seen),
    );
    expect(grid.querySelector('[data-show-part="total"]')).not.toHaveTextContent(seen);
    expect(within(grid).getAllByText(seen)).toHaveLength(1);
    // A run field is named once, with no run entry left to mark.
    expect(
      screen.getByText(/^Contestants may have seen .* of some runs\./),
    ).toBeVisible();
    expect(asked.at(-1)).toEqual({
      always: { values: ['total'] },
      after_release: { outputs: ['compiled'] },
    });
  });

  it('shows the summary and sends confirm and asked when a save asks first', async () => {
    const { sent } = taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
      answer: () =>
        problem(409, 'confirmation_required', {
          detail: 'The contest is running. Publish this change now?',
          changes: [],
          regrades: 0,
          ...unchanged,
          asked: 'b1c2d3e:12',
        }),
    });
    const { inputs } = await openTask();
    fill(fieldIn(inputs, 'code', 'Label shown to contestants'), 'Your solution');
    await save();
    const bar = screen.getByRole('region', { name: 'Save the task' });
    expect(await within(bar).findByText("Nobody's result changes.")).toBeVisible();
    await userEvent.click(
      within(bar).getByRole('button', { name: 'Publish the change' }),
    );
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).toMatchObject({ confirm: true, asked: 'b1c2d3e:12' });
  });
});

describe('the preview of what contestants see', { timeout: 30_000 }, () => {
  /** A made-up graded submission whose values are `listed`, each 7. */
  function resultOf(listed: string[]) {
    return {
      id: '00000000-0000-0000-0000-000000000000',
      attempt: 1,
      status: 'graded',
      compiled: 1,
      limit: null,
      reason: null,
      reveal_at: null,
      inputs: {},
      once: { reports: {}, outcomes: {}, texts: {} },
      runs: [],
      run_values: listed.map((name) => ({
        name,
        number: '7',
        text: null,
        waiting: false,
        self_reported: false,
        show: 'always',
        facts: null,
        runs: null,
        values: null,
      })),
    };
  }

  /** The preview's answer for each body it is sent: the values the show lists at the moment, and two runs hidden. */
  function echoPreview(bodies: unknown[]) {
    server.use(
      http.post(`${TASK_API}/show-preview`, async ({ request }) => {
        const body = (await request.json()) as {
          show: Record<string, { values?: string[] }>;
          moment: string;
        };
        bodies.push(body);
        const listed = [
          ...(body.show.always?.values ?? []),
          ...(body.moment === 'always' ? [] : (body.show[body.moment]?.values ?? [])),
        ];
        return HttpResponse.json({
          hidden: 2,
          moment: body.moment,
          result: resultOf(listed),
          sample: [{ fraction: '0.5', time_ms: '12' }],
        });
      }),
    );
  }

  const islands = `${ISLANDS}scoring:
  values: {total: 1}
`;
  const form = runForm('unicon/classic@v6', [
    declared('code', 'file'),
    declared('input', 'file'),
  ]);

  it('changes as a cell is toggled, at the moment picked, and counts the runs hidden', async () => {
    const bodies: unknown[] = [];
    taskBackend({ content: islands, form });
    echoPreview(bodies);
    await openTask();
    const preview = await screen.findByRole('region', { name: "A contestant's page" });
    expect(await within(preview).findByText('2 runs hidden')).toBeVisible();
    expect(within(preview).queryByLabelText('Values')).toBeNull();
    await userEvent.click(cell('total', 'After release'));
    const part = screen.getByRole('region', { name: 'Preview' });
    await userEvent.click(within(part).getByRole('radio', { name: 'After release' }));
    await waitFor(() =>
      expect(within(preview).getByLabelText('Values')).toHaveTextContent('total7'),
    );
    await userEvent.click(
      within(part).getByRole('radio', { name: 'After the deadline' }),
    );
    await waitFor(() => expect(within(preview).queryByLabelText('Values')).toBeNull());
    expect(bodies.at(-1)).toEqual({
      show: { after_release: { values: ['total'] } },
      moment: 'after_deadline',
    });
  });

  it('fills the sample result with the made-up run the preview gives', async () => {
    taskBackend({ content: islands, form });
    echoPreview([]);
    await openTask();
    const table = await screen.findByRole('table', { name: 'A sample result' });
    await waitFor(() =>
      expect(within(table).getAllByRole('row')[1]).toHaveTextContent('0.512'),
    );
  });

  it('opens a text as the contestant’s page does, with a stand-in for what the step wrote', async () => {
    taskBackend({ content: islands, form });
    server.use(
      ...verdictWorkflow(),
      http.post(`${TASK_API}/show-preview`, () =>
        HttpResponse.json({
          hidden: 0,
          moment: 'always',
          result: {
            ...resultOf([]),
            once: { reports: {}, outcomes: {}, texts: { log: { name: 'log' } } },
          },
          sample: [],
        }),
      ),
    );
    await openTask();
    const preview = await screen.findByRole('region', { name: "A contestant's page" });
    await userEvent.click(
      await within(preview).findByRole('button', { name: 'Show log' }),
    );
    expect(
      await within(preview).findByText(
        'A contestant sees the text the step wrote here.',
      ),
    ).toBeVisible();
  });

  it('shows a sample outcome by its word in its colour', async () => {
    taskBackend({ content: islands, form });
    server.use(
      ...verdictWorkflow(),
      http.post(`${TASK_API}/show-preview`, () =>
        HttpResponse.json({
          hidden: 0,
          moment: 'always',
          result: resultOf([]),
          sample: [
            {
              fraction: '0.5',
              time_ms: '12',
              verdict: { word: 'accepted', colour: 'green' },
            },
          ],
        }),
      ),
    );
    await openTask();
    const table = await screen.findByRole('table', { name: 'A sample result' });
    const word = await within(table).findByText('accepted');
    expect(word.closest('.mantine-Badge-root')).toHaveStyle({
      backgroundColor: uniconTokens.status.green.dark[0],
    });
  });

  it('asks again once a save changes the draft, though the show it sends is the same', async () => {
    let saved = publishedTask;
    let asked = 0;
    taskBackend({
      content: `${islands}  show:\n    always:\n      values: [total]\n`,
      form,
      answer: () => {
        saved = { ...publishedTask, head: 'f'.repeat(20) };
        return HttpResponse.json(PUBLISHED);
      },
    });
    server.use(
      http.get(TASK_API, () => HttpResponse.json(saved)),
      http.post(`${TASK_API}/show-preview`, () => {
        asked += 1;
        return HttpResponse.json({
          hidden: 0,
          moment: 'always',
          result: resultOf([`answer${String(asked)}`]),
          sample: [],
        });
      }),
    );
    const { inputs } = await openTask();
    expect(await screen.findByText('answer1')).toBeVisible();
    fill(fieldIn(inputs, 'code', 'Label shown to contestants'), 'Your solution');
    await save();
    expect(await screen.findByText('answer2')).toBeVisible();
  });

  it('says why when the task could not be read, rather than waiting', async () => {
    taskBackend({ content: islands, form });
    server.use(http.get(TASK_API, () => problem(500, 'internal_error')));
    await openTask();
    const part = await screen.findByRole('region', { name: 'Preview' });
    expect(
      await within(part).findByRole('button', { name: /Try again/ }),
    ).toBeVisible();
  });

  it('previews a task never published', async () => {
    taskBackend({ content: islands, form });
    echoPreview([]);
    server.use(
      http.get(TASK_API, () => HttpResponse.json({ ...publishedTask, latest: null })),
    );
    await openTask();
    const preview = await screen.findByRole('region', { name: "A contestant's page" });
    expect(await within(preview).findByText('2 runs hidden')).toBeVisible();
  });

  it('words a show the save would refuse as the save does', async () => {
    taskBackend({ content: islands, form });
    server.use(
      http.post(`${TASK_API}/show-preview`, () =>
        problem(422, 'invalid_definition', {
          errors: [
            {
              path: ['scoring', 'show', 'always', 'values', 0],
              message: 'There is no value nope.',
            },
          ],
        }),
      ),
    );
    await openTask();
    const preview = await screen.findByRole('region', { name: "A contestant's page" });
    expect(await within(preview).findByText('There is no value nope.')).toBeVisible();
  });
});

describe('a publication’s checks', { timeout: 30_000 }, () => {
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  it('reads never checked, and still saves', async () => {
    const { sent } = taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    const latest = publications[1];
    server.use(
      http.get(TASK_API, () =>
        HttpResponse.json({
          ...publishedTask,
          latest: latest === undefined ? null : { ...latest, check: 'unchecked' },
        }),
      ),
    );
    const { inputs } = await openTask();
    expect(screen.getAllByText(/was never checked/).length).toBeGreaterThan(0);
    fill(fieldIn(inputs, 'code', 'Label shown to contestants'), 'Your solution');
    await save();
    expect(
      await screen.findByText('Saved and published as publication 4.'),
    ).toBeVisible();
    expect(sent).toHaveLength(1);
  });

  it('turns a checking publication refused on the checks nudge, and does not poll', async () => {
    taskBackend({
      content: ISLANDS,
      form: runForm('unicon/classic@v6', [
        declared('code', 'file'),
        declared('input', 'file'),
      ]),
    });
    const latest = publications[1];
    let refused = false;
    const reads: string[] = [];
    server.use(
      http.get(TASK_API, ({ request }) => {
        reads.push(new URL(request.url).pathname);
        return HttpResponse.json({
          ...publishedTask,
          latest:
            latest === undefined
              ? null
              : {
                  ...latest,
                  check: refused ? 'refused' : 'checking',
                  failed_checks: refused
                    ? [
                        {
                          index: 1,
                          failing: ['score is 0, not 100.'],
                          runs: [
                            {
                              id: '4aa75331ae4d',
                              key: { input: 'samples/1.in', seed: 7 },
                              reports: { time_ms: '12' },
                              outcomes: {
                                verdict: { word: 'wrong_answer', colour: 'red' },
                              },
                              state: null,
                            },
                            {
                              id: '39b23f659776',
                              key: {},
                              reports: { time_ms: '13' },
                              outcomes: {},
                              state: null,
                            },
                          ],
                          steps: {},
                          values: {},
                          error: null,
                        },
                      ]
                    : [],
                  failed_programs: refused
                    ? [
                        {
                          name: 'compare',
                          files: ['checker/'],
                          log: "checker.cpp:3: error: expected ';'",
                        },
                        { name: 'judge', files: ['judge/', 'lib.py'], log: '' },
                      ]
                    : [],
                },
        });
      }),
    );
    await openTask();
    openStream();
    expect(
      (await screen.findAllByText(/Its checks are still running/)).length,
    ).toBeGreaterThan(0);
    const settled = reads.length;
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(reads).toHaveLength(settled);
    refused = true;
    nudge('checks');
    // Each run by its row and what it is given, never by its id.
    const run = await screen.findByText(/^Run 1 ·/);
    expect(run).toHaveTextContent(
      'Run 1 · 1.in · seed 7: time_ms 12 · verdict wrong_answer',
    );
    expect(screen.getByText(/^Run 2:/)).toHaveTextContent('Run 2: time_ms 13');
    expect(screen.queryByText(/4aa75331ae4d|39b23f659776/)).toBeNull();
    // The outcome is a badge in the colour the server sends.
    expect(
      within(run).getByText('wrong_answer').closest('.mantine-Badge-root'),
    ).toHaveStyle({ backgroundColor: uniconTokens.status.red.dark[0] });
    const programs = screen.getByRole('list', { name: 'Programs that do not compile' });
    expect(programs).toHaveTextContent('compare does not compile (checker/)');
    expect(
      within(programs).getByLabelText('Compiler log of compare'),
    ).toHaveTextContent("checker.cpp:3: error: expected ';'");
    expect(programs).toHaveTextContent('judge does not compile (judge/, lib.py)');
    expect(screen.queryByLabelText('Compiler log of judge')).toBeNull();
    expect(screen.getAllByText(/was refused/).length).toBeGreaterThan(0);
    expect(reads.length).toBeGreaterThan(settled);
  });
});

describe('scoring while what it reads is not in', { timeout: 60_000 }, () => {
  beforeEach(() => {
    Range.prototype.getClientRects = () => {
      const rects = [] as unknown as DOMRectList;
      Object.defineProperty(rects, 'length', { value: 0 });
      rects.item = () => null;
      return rects;
    };
  });

  /** Islands with a value that reads the workflow's time_ms output. */
  const SCORED = `${ISLANDS}scoring:
  values:
    total: {block: sum, over: {runs: all}, of: {run: [all, time_ms]}}
`;
  const SCORED_LINES = { total: 'sum(all.time_ms)' };
  const islands = () =>
    runForm('unicon/classic@v6', [declared('code', 'file'), declared('input', 'file')]);

  it('reads an output as a number once the workflow is read', async () => {
    taskBackend({ content: SCORED, form: islands(), lines: SCORED_LINES });
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });

    expect((await within(scoring).findAllByText('number'))[0]).toBeVisible();
    expect(within(scoring).queryByText('to fix')).toBeNull();
  });

  it('calls no output unknown while the workflow is still being read', async () => {
    taskBackend({ content: SCORED, form: islands(), lines: SCORED_LINES });
    server.use(
      http.get('/api/v1/workflows/:owner/:name/versions/:version', async () => {
        await delay('infinite');
        return HttpResponse.json({});
      }),
    );
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });

    expect(within(scoring).queryByText('to fix')).toBeNull();
    expect(scoring).not.toHaveTextContent('could not be read');
    expect(screen.queryByText(/time_ms/)).toBeNull();
  });

  it('says the workflow could not be read, and calls no output unknown', async () => {
    taskBackend({ content: SCORED, form: islands(), lines: SCORED_LINES });
    server.use(
      http.get('/api/v1/workflows/:owner/:name/versions/:version', () =>
        problem(404, 'not_found'),
      ),
    );
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });

    expect(
      await within(scoring).findByText(/The workflow could not be read/),
    ).toBeVisible();
    expect(within(scoring).queryByText('to fix')).toBeNull();
  });

  it('says the blocks could not be loaded, rather than hiding the formulas', async () => {
    taskBackend({ content: SCORED, form: islands(), lines: SCORED_LINES });
    server.use(http.get('/api/v1/blocks', () => problem(500, 'internal')));
    await openTask();
    const scoring = await screen.findByRole('region', { name: 'Scoring' });

    expect(
      await within(scoring).findByText(
        /The blocks formulas are made of could not be loaded/,
      ),
    ).toBeVisible();
    expect(within(scoring).getByRole('button', { name: 'Add a value' })).toBeDisabled();
  });

  it('has no Scoring or Checks card while the saved workflow cannot be read', async () => {
    taskBackend({ content: SCORED });
    await openTask();

    expect(screen.queryByRole('region', { name: 'Scoring' })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Checks' })).toBeNull();
  });

  it('has no Scoring or Checks card when no workflow is saved', async () => {
    taskBackend({
      content: 'name: Islands\n',
      form: { ...islands(), workflow: null },
    });
    await openTask();

    expect(screen.queryByRole('region', { name: 'Scoring' })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Checks' })).toBeNull();
  });
});

describe('the toolchains', { timeout: 30_000 }, () => {
  const TOOLED = `name: Sum
workflow: unicon/checked@v1
environment:
  python:
    version: "3.15"
    packages: [numpy>=2.3]
`;

  it('reads each language of the environment and sends the rows as the request holds them', async () => {
    const { sent } = taskBackend({ content: TOOLED, form: CHECKED });
    await openTask();
    const card = screen.getByRole('region', { name: 'Toolchains' });
    expect(within(card).getByRole('textbox', { name: 'Language' })).toHaveValue(
      'python',
    );
    expect(within(card).getByRole('textbox', { name: 'Version' })).toHaveValue('3.15');
    expect(within(card).getByRole('textbox', { name: /^Packages/ })).toHaveValue(
      'numpy>=2.3',
    );

    fill(within(card).getByRole('textbox', { name: /^Conda packages/ }), 'pandas\n\n');
    await userEvent.click(within(card).getByRole('button', { name: 'Add a language' }));
    const language = nth(within(card).getAllByRole('textbox', { name: 'Language' }), 1);
    fill(language, 'cpp');
    // The language is named as the server names it.
    expect(await within(card).findByText('C++')).toBeVisible();
    const conda = nth(
      within(card).getAllByRole('textbox', { name: /^Conda packages/ }),
      1,
    );
    fill(conda, 'gtest\neigen');
    await userEvent.click(within(card).getByRole('button', { name: 'Add a language' }));
    const rust = nth(within(card).getAllByRole('textbox', { name: 'Language' }), 2);
    fill(rust, 'rust');
    const edition = nth(within(card).getAllByRole('textbox', { name: 'Edition' }), 2);
    fill(edition, '2021');
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    expect(within(bar).getByRole('list', { name: 'What changed' })).toHaveTextContent(
      'Toolchains',
    );
    await save();

    await expect.poll(() => sent.length).toBe(1);
    expect(written(sent[0])['environment']).toEqual({
      python: { version: '3.15', conda: ['pandas'], packages: ['numpy>=2.3'] },
      cpp: { conda: ['gtest', 'eigen'] },
      rust: { edition: '2021' },
    });
  });

  it('holds back two rows for one language, and shows the server’s word on a language', async () => {
    const { sent } = taskBackend({
      content: TOOLED,
      form: CHECKED,
      answer: () =>
        HttpResponse.json({
          version: '5e6f',
          errors: [
            {
              path: ['environment', 'python', 'version'],
              message: 'python offers 3.15.',
            },
          ],
          held_back: [],
        }),
    });
    await openTask();
    const card = screen.getByRole('region', { name: 'Toolchains' });
    await userEvent.click(within(card).getByRole('button', { name: 'Add a language' }));
    const language = nth(within(card).getAllByRole('textbox', { name: 'Language' }), 1);
    fill(language, 'python');
    const bar = await screen.findByRole('region', { name: 'Save the task' });
    expect(
      await within(bar).findByText(/Two toolchains are for “python”\. Keep one\./),
    ).toBeVisible();
    expect(within(bar).getByRole('button', { name: 'Save' })).toBeDisabled();

    const second = nth(
      within(card).getAllByRole('button', { name: 'Remove python' }),
      1,
    );
    await userEvent.click(second);
    fill(within(card).getByRole('textbox', { name: 'Version' }), '3.9');
    await save();

    await expect.poll(() => sent.length).toBe(1);
    expect(written(sent[0])['environment']).toEqual({
      python: { version: '3.9', packages: ['numpy>=2.3'] },
    });
    const now = await screen.findByRole('region', { name: 'Toolchains' });
    expect(await within(now).findByText('python offers 3.15.')).toBeVisible();
  });
});
