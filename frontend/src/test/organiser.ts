import { http, HttpResponse } from 'msw';
import type {
  FileContent,
  ListedContest,
  ListedTask,
  Publication,
  Published,
  SaveEffect,
  Settings,
  TaskRequest,
  TaskStanding,
  TaskState,
  TreeEntry,
  WriteSettings,
} from '@/api/schema';
import { PICTURES, listedContest, listedContests, taskMay } from './may';
import { problem, signedInAs } from './server';
import { columnLines, storedLines } from './formulas';

/**
 * The organiser's world for the tests: the acme org, its contests, the spring
 * contest's tasks, and the files of the spring contest and its sum task. Each
 * handler answers for any org, contest or task name, so a test only overrides
 * what it is about, at the addresses below.
 */
export const ORG_API = '/api/v1/orgs/:org';
export const CONTEST_API = `${ORG_API}/contests/:contest`;
export const TASK_API = `${CONTEST_API}/tasks/:task`;

// Lists

/** The org's contests as the list gives them, both drafts in October 2026. */
export const contests: ListedContest[] = listedContests().map((contest, index) => {
  const day = index === 0 ? '2026-10-20' : '2026-10-01';
  return { ...contest, start: `${day}T09:00:00Z`, end: `${day}T14:00:00Z` };
});
const tasks: ListedTask[] = [
  { name: 'sort', may_manage: true },
  { name: 'sum', may_manage: true },
];

export const contestList = http.get(`${ORG_API}/contests`, () =>
  HttpResponse.json(contests),
);
export const taskList = http.get(`${CONTEST_API}/tasks`, () =>
  HttpResponse.json(tasks),
);

/**
 * Signed in as someone holding a role only at spring's sum: the org's
 * contests and spring's tasks list the ones they hold a role in, and spring
 * itself is refused.
 */
export const onlyAtSum = [
  http.get(`${ORG_API}/contests`, () =>
    HttpResponse.json([listedContest('spring', null)]),
  ),
  http.get(CONTEST_API, () => problem(403, 'forbidden')),
  http.get(`${CONTEST_API}/organise/tasks`, () =>
    HttpResponse.json(standings.filter((standing) => standing.task.name === 'sum')),
  ),
  http.get(`${CONTEST_API}/tasks`, () =>
    HttpResponse.json([{ name: 'sum', may_manage: true }]),
  ),
  ...signedInAs(null, {
    roles: [
      { names: { org: 'acme', contest: 'spring', task: 'sum' }, role: 'manager' },
    ],
    orgs: ['acme'],
    contests: [{ org: 'acme', contest: 'spring', task: null }],
    tasks: [{ org: 'acme', contest: 'spring', task: 'sum' }],
  }),
];

/**
 * Signed in as a manager only at spring: the org's contests list spring
 * alone, and spring's own read tells a manager's flags.
 */
export const onlyAtSpring = [
  http.get(`${ORG_API}/contests`, () =>
    HttpResponse.json([listedContest('spring', 'manager')]),
  ),
  http.get(CONTEST_API, () => HttpResponse.json(listedContest('spring', 'manager'))),
  ...signedInAs(null, {
    roles: [{ names: { org: 'acme', contest: 'spring', task: null }, role: 'manager' }],
    orgs: ['acme'],
    contests: [{ org: 'acme', contest: 'spring', task: null }],
    tasks: [],
  }),
];

// Making one

/**
 * A list and the create beside it, as the backend keeps them: the create
 * makes the thing before it answers, 201 with its name, and the list carries
 * the new name from then on. `sent` holds each create's body, in turn.
 */
export function listAndCreate(path: string, existing: { name: string }[]) {
  const listed = [...existing];
  const sent: unknown[] = [];
  const handlers = [
    http.get(path, () => HttpResponse.json(listed)),
    http.post(path, async ({ request }) => {
      const body = (await request.json()) as { name: string };
      sent.push(body);
      listed.push({ ...existing[0], name: body.name });
      return HttpResponse.json({ name: body.name }, { status: 201 });
    }),
  ];
  return { handlers, sent };
}

// A task's state and publications

/** What a published save does when it moves nobody's result, in the server's words. */
export const unchanged: SaveEffect = {
  results_change: false,
  summary: "Nobody's result changes.",
  runs_again: ['No submission runs again: what runs, and how, is the same.'],
  scores: ['No score changes.'],
  reading: ['Nothing contestants read changes.'],
};

/** A task save's answer once it publishes: publication 3, moving nobody's result. */
export function published(overrides: Partial<Published> = {}): Published {
  return {
    number: 3,
    grading_changed: false,
    changes: [],
    notes: [],
    regraded: 0,
    rescored: 0,
    effect: unchanged,
    check: null,
    regrade: null,
    ...overrides,
  };
}

export const publications: Publication[] = [
  {
    number: 1,
    version: '1a2b3c4d5e6f7a8b9c0d',
    grading_changed: true,
    changes: ['grade.yml added'],
    at: '2026-09-20T10:00:00Z',
    check: null,
    failed_checks: [],
    failed_programs: [],
  },
  {
    number: 2,
    version: '2b3c4d5e6f7a8b9c0d1e',
    grading_changed: false,
    changes: [],
    at: '2026-09-21T10:00:00Z',
    check: null,
    failed_checks: [],
    failed_programs: [],
  },
];

export const publishedTask: TaskState = {
  head: '2b3c4d5e6f7a8b9c0d1e',
  latest: publications[1] ?? null,
  draft: false,
  errors: [],
  statement_written: true,
  head_statement_written: true,
  missing: [],
  toolchains: {},
  results: { history: [], released: false },
  may: taskMay('admin'),
};

export const draftTask: TaskState = {
  head: '3c4d5e6f7a8b9c0d1e2f',
  latest: publications[1] ?? null,
  draft: true,
  errors: [
    {
      path: ['inputs', 'setter', 0, 'value'],
      message: 'There is no file under data/hidden/ in the task.',
    },
  ],
  statement_written: true,
  head_statement_written: true,
  missing: [
    { part: 'inputs', text: 'There is no file under data/hidden/ in the task.' },
  ],
  toolchains: {},
  results: { history: [], released: false },
  may: taskMay('admin'),
};

export const taskState = http.get(TASK_API, () =>
  HttpResponse.json({ ...publishedTask, pictures: PICTURES }),
);
export const publicationList = http.get(`${TASK_API}/publications`, () =>
  HttpResponse.json(publications),
);

// Where each of the spring contest's tasks stands

/**
 * The spring contest's tasks in its order: sort, on its first publication,
 * due a week after its release, and sum, with no due, whose last save left a draft with errors on its
 * second publication.
 */
export const standings: TaskStanding[] = [
  {
    task: { name: 'sort' },
    label: 'A',
    withdrawn: false,
    submissions: 0,
    take_out: 'remove',
    marks: null,
    state: { ...publishedTask, latest: publications[0] ?? null },
    timeline: {
      release_at: '2026-10-01T09:00:00Z',
      due: '2026-10-08T09:00:00Z',
      closes: '2026-10-15T09:00:00Z',
    },
  },
  {
    task: { name: 'sum' },
    label: 'B',
    withdrawn: false,
    submissions: 0,
    take_out: 'remove',
    marks: null,
    state: draftTask,
    timeline: {
      release_at: '2026-10-01T09:00:00Z',
      due: null,
      closes: '2026-10-15T09:00:00Z',
    },
  },
];

export const standingList = http.get(`${CONTEST_API}/organise/tasks`, () =>
  HttpResponse.json(standings),
);

// Repo files

/** Where the download door serves the sum task's files. */
const DOWNLOADS = '/-/downloads/acme/spring/sum';

/** The commit every listed file was last changed at. */
const LISTED_AT = '9f8e7d6c5b4a39281706f5e4d3c2b1a098765432';

/** The commit every file read was last changed at. */
const SAVED_AT = '3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d';

/** One entry of a folder as `GET <place>/tree?path=` lists it: a file, nothing else said. */
export function treeEntry(
  overrides: Pick<TreeEntry, 'path'> & Partial<TreeEntry>,
): TreeEntry {
  return {
    kind: 'file',
    size: null,
    upload: null,
    start: null,
    token: null,
    version: null,
    unicon: false,
    href: null,
    ...overrides,
  };
}

/** A file as `GET <place>/files/<path>` answers it: text, read at `SAVED_AT`. */
export function fileContent(
  overrides: Pick<FileContent, 'path' | 'content' | 'token'> & Partial<FileContent>,
): FileContent {
  return {
    encoding: 'utf-8',
    upload: null,
    version: SAVED_AT,
    href: null,
    ...overrides,
  };
}

/** A file of the sum task as listed, with its link at the download door. */
const listed = (path: string, size: number) =>
  treeEntry({
    path,
    size,
    version: LISTED_AT,
    href: `${DOWNLOADS}/versions/${LISTED_AT}/${path}`,
  });

/** Folder by folder, as `GET <place>/tree?path=` answers. */
const taskTree: Record<string, TreeEntry[]> = {
  '': [
    { ...listed('task.yaml', 120), unicon: true },
    treeEntry({ path: 'data', kind: 'directory' }),
    listed('statement.md', 40),
  ],
  data: [treeEntry({ path: 'data/testcases', kind: 'directory' })],
  'data/testcases': [
    listed('data/testcases/1.in', 4),
    listed('data/testcases/logo.png', 11),
  ],
};

const contestTree: Record<string, TreeEntry[]> = {
  '': [treeEntry({ path: 'contest.yaml', size: 80, version: LISTED_AT })],
};

/** A file of the sum task as read, with its link at the download door. */
const saved = (
  path: string,
  content: string,
  token: string,
  more: Partial<FileContent> = {},
) =>
  fileContent({
    path,
    content,
    token,
    href: `${DOWNLOADS}/versions/${SAVED_AT}/${path}`,
    ...more,
  });

export const files: Record<string, FileContent> = {
  'statement.md': saved(
    'statement.md',
    'Write the sum of two numbers.\n',
    'token-statement',
  ),
  'data/testcases/1.in': saved('data/testcases/1.in', '1 2\n', 'token-1-in'),
  'data/testcases/logo.png': saved(
    'data/testcases/logo.png',
    'iVBORw0KGgoA//4=',
    'token-logo',
    {
      encoding: 'base64',
    },
  ),
  'contest.yaml': fileContent({
    path: 'contest.yaml',
    content: [
      'name: Spring',
      'start: 2026-10-01T09:00:00Z',
      'end: 2026-10-15T09:00:00Z',
      'state: draft',
      'visibility: signed-in',
      'tasks:',
      '  - id: sort',
      '  - id: sum',
      '',
    ].join('\n'),
    token: 'token-contest-yaml',
  }),
};

function treeAnswer(tree: Record<string, TreeEntry[]>) {
  return ({ request }: { request: Request }) =>
    HttpResponse.json(tree[new URL(request.url).searchParams.get('path') ?? ''] ?? []);
}

/** The client sends a file's path as one segment, its slashes encoded. */
function fileAnswer({ params }: { params: Record<string, unknown> }) {
  const path = decodeURIComponent(String(params['path']));
  const file = files[path];
  if (file === undefined) return problem(404, 'not_found');
  return HttpResponse.json(file);
}

const OURS = [{ id: 'ours', name: 'Our machines (Unicon)' }];

/** What the server says a contest's entry is where its settings say nothing. */
const ENTRY_DEFAULTS: Settings['defaults'] = {
  ways: [{ signup: {} }],
  approval: { invite: 'auto', signup: 'manual' },
};

/**
 * Settings as the server answers them for a form, read at `token`, offering
 * `machines`, with `opening` keeping a draft from opening.
 */
export function settingsOf(
  values: Record<string, unknown> | null,
  token: string | null = 'token-contest-yaml',
  machines: Settings['machines'] = OURS,
  opening: Settings['opening'] = [],
): Settings {
  return {
    values,
    unreadable: values === null ? 'The file does not hold named settings.' : null,
    token,
    version: SAVED_AT,
    machines,
    pool: typeof values?.['machines'] === 'string' ? values['machines'] : 'ours',
    formulas: columnLines(values),
    opening,
    defaults: ENTRY_DEFAULTS,
  };
}

/**
 * A task's request as the server answers it, read at `token`, each value
 * with its line, plainly or as `lines` says by name.
 */
export function taskRequestOf(
  request: Record<string, unknown>,
  token = 'token-task-yaml',
  lines: Readonly<Record<string, string>> = {},
): TaskRequest {
  return {
    request,
    token,
    version: SAVED_AT,
    formulas: storedLines(request, lines),
  };
}

/** The contest's settings as values: `contest.yaml` above. */
export const contestValues = {
  name: 'Spring',
  start: '2026-10-01T09:00:00Z',
  end: '2026-10-15T09:00:00Z',
  state: 'draft',
  visibility: 'signed-in',
  tasks: [{ id: 'sort' }, { id: 'sum' }],
};

/**
 * The contest's settings, read and saved as values, holding `current`. Each
 * save is taken and the settings become its values, except that with
 * `conflictWith` the first is refused as a conflict and the settings become
 * those instead, as if someone else had saved them; a save with a token since
 * saved over is refused so too. Each save taken answers `notes`. `sent` holds
 * each save's body, and `elsewhere` is someone else saving `values`. Its
 * handlers go before `repoFiles`.
 */
export function contestSettings({
  current = contestValues,
  conflictWith,
  notes = [],
  machines,
  opening = [],
}: {
  current?: Record<string, unknown> | null;
  conflictWith?: Record<string, unknown>;
  notes?: string[];
  machines?: Settings['machines'];
  /** What keeps the draft from opening, as each read answers it. */
  opening?: Settings['opening'];
} = {}) {
  let settings = settingsOf(current, 'token-1', machines, opening);
  let conflicted = conflictWith === undefined;
  const sent: WriteSettings[] = [];
  const handlers = [
    http.get(`${CONTEST_API}/settings`, () => HttpResponse.json(settings)),
    http.put(`${CONTEST_API}/settings`, async ({ request }) => {
      const body = (await request.json()) as WriteSettings;
      sent.push(body);
      if (!conflicted && conflictWith !== undefined) {
        conflicted = true;
        settings = settingsOf(conflictWith, 'token-2');
        return problem(409, 'conflict');
      }
      if (body.token !== settings.token) return problem(409, 'conflict');
      const token = `token-${String(sent.length + 2)}`;
      settings = settingsOf(body.values, token);
      return HttpResponse.json({ version: `version-${token}`, notes });
    }),
  ];
  let times = 0;
  const elsewhere = (values: Record<string, unknown>) => {
    settings = settingsOf(values, `token-elsewhere-${String(++times)}`);
  };
  return { handlers, sent, elsewhere };
}

/** Both repos' trees, files and settings, read-only; a test adds the writes it needs. */
export const repoFiles = [
  http.get(`${CONTEST_API}/tree`, treeAnswer(contestTree)),
  http.get(`${TASK_API}/tree`, treeAnswer(taskTree)),
  http.get(`${CONTEST_API}/files/:path`, fileAnswer),
  http.get(`${TASK_API}/files/:path`, fileAnswer),
  http.get(`${CONTEST_API}/settings`, () =>
    HttpResponse.json(settingsOf(contestValues)),
  ),
  // Each task's request gives it its own name as its title.
  http.get(`${TASK_API}/request`, ({ params }) =>
    HttpResponse.json(
      taskRequestOf({ name: String(params['task']), workflow: 'unicon/classic@v6' }),
    ),
  ),
];
