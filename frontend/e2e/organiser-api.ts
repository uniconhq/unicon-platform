import type { Page } from '@playwright/test';
import type { components } from '../src/api/schema';
import { specCatalogue } from '../src/test/catalogue';
import { requestOf } from '../src/test/task-values';
import { json, refuse } from './answers';
import {
  contestValuesOf,
  formulaChecks,
  settingsOf,
  taskRequestOf,
  workflowVersionOf,
} from './settings';

type Schemas = components['schemas'];

/** What an admin may do at a contest or a task, as the server says. */
const ADMIN_MAY: Schemas['PlaceMay'] = {
  manage: true,
  edit_admin_settings: true,
  locked_keys: [],
  see_people: true,
  manage_people: true,
  give_admin: true,
};

/** The version the uploaded file of run 1 was last changed at. */
const UPLOADED_AT = 'a1b2c3d4e5f6a7b8c9d0a1b2c3d4e5f6a7b8c9d0';

const CLASSIC_ITEM: Schemas['WorkflowItem'] = {
  description: '',
  yanked: {},
  owner: 'unicon',
  name: 'classic',
  versions: ['v6'],
  editable: false,
};

/**
 * The inputs a task's form reads of unicon/classic@v6, titled for the form,
 * with no steps: a stand-in, not deploy's, which names the solution `code`, a
 * folder, and has an input and an answer.
 */
export const CLASSIC = `inputs:
  submission: {type: file, title: Solution}
  language: {type: enum, options: [c, cpp, java, kotlin, python, javascript, typescript, csharp, rust, r, ruby], title: Language}
  time_limit: {type: number, title: Time limit, unit: seconds, help: The CPU time the program may use on each run.}
  memory_limit: {type: number, title: Memory limit, unit: MB}
steps: []
`;

/** What the stub's server holds, which two people's pages may share. */
export function organiserState() {
  return {
    orgMade: false,
    contestMade: true,
    taskMade: true,
    /** Whether sum's statement is more than its starter's placeholder. */
    statementWritten: true,
    published: 1,
    statement: 'Write the sum.\n',
    statementSaves: 0,
    saved: null as unknown,
    contestYaml:
      'name: Spring 2026\nstart: 2030-10-01T09:00:00Z\nend: 2030-10-01T14:00:00Z\nstate: draft\nvisibility: signed-in\ntasks:\n  - id: sum\n',
    /** The contest's settings as last saved, or none while `contestYaml` holds them. */
    contestValues: null as Record<string, unknown> | null,
    contestSaves: 0,
    /** The task's request as last saved. */
    taskRequest: requestOf(
      'name: Sum\nworkflow: unicon/classic@v6\ninputs:\n  submission: {contestant: {label: Your solution}}\n  language: {contestant: {options: [python]}}\n  time_limit: 2\n  memory_limit: 256\n',
    ),
    taskSaves: [] as unknown[],
    results: { released: false, history: [] } as Schemas['Results'],
    /** How many gradings failed and wait, as the queue counts them. */
    failed: 0,
    /** The feed's queries, each as the page asked it. */
    feedAsked: [] as string[],
  };
}

/**
 * The organiser path against the dev server with the API stubbed, so it needs
 * no backend: make an org and land on its page, walk down to a task, open a
 * file and save it, and see the publication number the save answers with,
 * with the focus on that answer.
 * The stub keeps just enough state for each answer to follow from the last,
 * and refuses a save over settings or a task saved since they were read.
 */
export async function stubOrganiserApi(page: Page, state = organiserState()) {
  const taskState = (): Schemas['TaskState'] => ({
    head: `head-${String(state.published)}`,
    latest: {
      number: state.published,
      version: `head-${String(state.published)}`,
      grading_changed: state.published === 1,
      changes: [],
      at: '2026-09-29T09:00:00Z',
      check: null,
      failed_checks: [],
      failed_programs: [],
    },
    draft: false,
    errors: [],
    statement_written: true,
    head_statement_written: true,
    missing: [],
    toolchains: {},
    results: state.results,
    may: ADMIN_MAY,
  });

  await page.route('**/api/v1/time', (route) =>
    json(route, { now: '2026-09-29T10:00:00Z' } satisfies Schemas['ServerTime']),
  );
  await page.route('**/api/v1/workflows', (route) => json(route, [CLASSIC_ITEM]));
  await page.route('**/api/v1/workflow-search?**', (route) =>
    json(route, {
      items: [CLASSIC_ITEM],
      next: null,
    } satisfies Schemas['WorkflowSearch']),
  );
  await page.route('**/api/v1/workflows/unicon/classic/versions/v6', (route) =>
    json(route, workflowVersionOf(CLASSIC)),
  );
  await page.route('**/api/v1/blocks', (route) => json(route, specCatalogue()));
  await formulaChecks(page);
  await page.route('**/api/v1/workflows/unicon/classic/versions/v6/box*', (route) =>
    json(route, {
      newer_version: null,
      description: null,
      inputs: [],
      outputs: [],
    } satisfies Schemas['WorkflowBox']),
  );
  await page.route('**/api/v1/primitives', (route) => json(route, []));
  await page.route('**/api/v1/me', (route) =>
    json(route, {
      user: {
        id: 7,
        username: 'kenny',
        name: 'Kenny Lewi',
        avatar_url: null,
        email: 'kenny@example.org',
      },
      roles: state.orgMade
        ? [
            {
              names: { org: 'acme', contest: null, task: null },
              role: 'admin',
            },
          ]
        : [],
      orgs: state.orgMade ? ['acme'] : [],
      contests: [],
      tasks: [],
      workflow_owners: state.orgMade ? ['kenny', 'acme'] : ['kenny'],
      degraded: false,
    } satisfies Schemas['Me']),
  );

  await page.route(/\/api\/v1\/orgs/, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const task = '/api/v1/orgs/acme/contests/spring/tasks/sum';

    if (request.method() === 'POST' && path === '/api/v1/orgs') {
      state.orgMade = true;
      return json(route, { name: 'acme' }, 201);
    }
    if (path.endsWith('/roles') || path.endsWith('/invites')) return json(route, []);
    if (path === '/api/v1/orgs/acme') {
      return json(route, {
        display_name: '',
        description: '',
        may: {
          edit: true,
          create_contest: true,
          see_people: true,
          manage_people: true,
          give_admin: true,
          machines: true,
        },
      } satisfies Schemas['Org']);
    }
    if (path === '/api/v1/orgs/acme/questions') return json(route, []);
    if (path === '/api/v1/orgs/acme/contests/spring/home') {
      return json(route, {
        where: { org: 'acme', contest: 'spring' },
        name: 'Spring 2026',
        description: '',
        start: '2026-10-01T09:00:00Z',
        end: '2026-10-01T14:00:00Z',
        state: 'draft',
        now: '2026-09-29T10:00:00Z',
        registration: {
          contestant: null,
          invitations: [],
          registration_open: false,
          can_register: false,
          asks_code: false,
          refused: null,
          most: 1,
          fewest: 1,
          locks: 'start',
        },
        organises: true,
        tasks: [],
      });
    }
    if (path === '/api/v1/orgs/acme/contests/spring/settings') {
      if (request.method() === 'PUT') {
        const body = request.postDataJSON() as Schemas['WriteSettings'];
        if (body.token !== `token-contest-${String(state.contestSaves)}`)
          return refuse(route, 409, 'conflict', 'Someone saved a change meanwhile.');
        state.contestValues = body.values;
        state.contestSaves += 1;
        return json(route, {
          version: `v${String(state.contestSaves)}`,
          notes: [],
        } satisfies Schemas['Written']);
      }
      return json(route, {
        ...settingsOf(
          state.contestValues ?? contestValuesOf(state.contestYaml),
          `token-contest-${String(state.contestSaves)}`,
        ),
        opening: state.statementWritten
          ? []
          : [
              {
                card: 'statement',
                task: 'sum',
                text: 'A · sum: its statement is not written yet.',
              },
            ],
      } satisfies Schemas['Settings']);
    }
    const contest = '/api/v1/orgs/acme/contests/spring';
    if (
      [
        `${contest}/organise/contestants`,
        `${contest}/announcements`,
        `${contest}/organise/questions`,
        `${task}/announcements`,
        `${task}/gradings`,
      ].includes(path)
    ) {
      return json(route, []);
    }
    if (path === `${task}/show-preview`) {
      // A made-up graded submission: the first run of each run entry the
      // show lists always, its verdict made up as accepted.
      const body = request.postDataJSON() as {
        show: { always?: { runs?: { of: string }[] } };
        moment: Schemas['ShowPreview']['moment'];
      };
      return json(route, {
        hidden: 0,
        moment: body.moment,
        sample: [{ verdict: { word: 'accepted', colour: 'green' } }],
        result: {
          id: '00000000-0000-0000-0000-000000000000',
          attempt: 1,
          status: 'graded',
          reason: null,
          limit: null,
          compiled: 1,
          once: { reports: {}, outcomes: {}, texts: {} },
          inputs: {},
          reveal_at: null,
          run_values: [],
          runs: (body.show.always?.runs ?? []).map((entry) => ({
            group: entry.of,
            place: 1,
            id: null,
            dropped: false,
            key: {},
            state: null,
            reports: [],
            outcomes: [{ title: 'verdict', word: 'accepted', colour: 'green' }],
            texts: {},
          })),
        },
      } satisfies Schemas['ShowPreview']);
    }
    if ([`${contest}/gradings/queue`, `${task}/gradings/queue`].includes(path)) {
      return json(route, {
        queued: 0,
        dispatched: 0,
        failed: state.failed,
        total: state.failed,
      });
    }
    if (path === `${contest}/gradings`) {
      state.feedAsked.push(new URL(request.url()).searchParams.toString());
      return json(route, []);
    }
    if (path === `${task}/workflow-form`) {
      const input = (
        id: string,
        type: string,
        more: Partial<Schemas['DeclaredInput']>,
      ): Schemas['DeclaredInput'] => ({
        id,
        type,
        options: null,
        optional: false,
        title: null,
        help: null,
        unit: null,
        ...more,
      });
      return json(route, {
        workflow: 'unicon/classic@v6',
        newer: null,
        problem: null,
        inputs: [
          input('submission', 'file', { title: 'Solution' }),
          input('language', 'enum', {
            title: 'Language',
            options: [
              { id: 'c', name: 'C' },
              { id: 'cpp', name: 'C++' },
              { id: 'java', name: 'Java' },
              { id: 'kotlin', name: 'Kotlin' },
              { id: 'python', name: 'Python' },
              { id: 'javascript', name: 'JavaScript' },
              { id: 'typescript', name: 'TypeScript' },
              { id: 'csharp', name: 'C#' },
              { id: 'rust', name: 'Rust' },
              { id: 'r', name: 'R' },
              { id: 'ruby', name: 'Ruby' },
            ],
          }),
          input('time_limit', 'number', {
            title: 'Time limit',
            unit: 'seconds',
            help: 'The CPU time the program may use on each run.',
          }),
          input('memory_limit', 'number', { title: 'Memory limit', unit: 'MB' }),
        ],
        yanked: null,
        text_values: [],
        value_words: {},
        limits: { max: 50, count: 1, per: 30 },
      } satisfies Schemas['WorkflowForm']);
    }
    const spring: Schemas['ListedContest'] = {
      name: 'spring',
      state: 'draft',
      start: '2026-10-01T09:00:00Z',
      end: '2026-10-01T14:00:00Z',
      may: ADMIN_MAY,
    };
    if (path === '/api/v1/orgs/acme/contests') {
      if (request.method() === 'POST') {
        state.contestMade = true;
        return json(route, { name: 'spring' }, 201);
      }
      return json(route, state.contestMade ? [spring] : []);
    }
    if (path === contest) return json(route, spring);
    if (path === '/api/v1/orgs/acme/contests/spring/tasks') {
      if (request.method() === 'POST') {
        state.taskMade = true;
        return json(route, { name: 'sum' }, 201);
      }
      return json(route, state.taskMade ? [{ name: 'sum', may_manage: true }] : []);
    }
    if (path === '/api/v1/orgs/acme/contests/spring/organise/tasks/unlisted') {
      return json(route, []);
    }
    if (path === '/api/v1/orgs/acme/contests/spring/organise/tasks') {
      if (!state.taskMade) return json(route, []);
      return json(route, [
        {
          task: { name: 'sum' },
          label: 'A',
          marks: null,
          state: taskState(),
          timeline: {
            release_at: '2026-10-01T09:00:00Z',
            due: null,
            closes: '2026-10-01T14:00:00Z',
          },
          submissions: 0,
          take_out: null,
          withdrawn: false,
        },
      ] satisfies Schemas['TaskStanding'][]);
    }
    if (path === '/api/v1/orgs/acme/contests/spring/tree') {
      return json(route, [
        { path: 'contest.yaml', kind: 'file', size: 40, upload: null },
      ]);
    }
    if (path === task) return json(route, taskState());
    if (path === `${task}/publications`) return json(route, []);
    if (path === `${task}/history`) return json(route, []);
    if (path === `${task}/request`) {
      return json(
        route,
        taskRequestOf(state.taskRequest, `token-task-${String(state.published)}`),
      );
    }
    if (path === `${task}/save` && request.method() === 'POST') {
      const body = request.postDataJSON() as Schemas['SaveRequest'];
      if (
        body.request &&
        body.request.token !== `token-task-${String(state.published)}`
      )
        return refuse(route, 409, 'conflict', 'Someone saved a change meanwhile.');
      const statement = body.changes.find((change) => change.path === 'statement.md');
      if (statement && statement.token !== `token-${String(state.statementSaves + 1)}`)
        return refuse(route, 409, 'conflict', 'Someone saved a change meanwhile.');
      state.taskSaves.push(body);
      if (body.request) state.taskRequest = body.request.request;
      if (statement !== undefined) {
        state.saved = statement;
        state.statement = statement.content ?? '';
        state.statementSaves += 1;
        state.statementWritten = true;
      }
      state.published += 1;
      return json(route, {
        number: state.published,
        grading_changed: true,
        check: null,
        regrade: null,
        changes: ['The time limit changes.'],
        notes: [],
        regraded: 0,
        rescored: 0,
        effect: {
          results_change: false,
          summary: "Nobody's result changes.",
          runs_again: [
            'No submission runs again: there are none yet.',
            'The time limit changes.',
          ],
          scores: ['No score changes.'],
          reading: ['Nothing contestants read changes.'],
        },
      } satisfies Schemas['Published']);
    }
    if (path === `${task}/tree`) {
      const folder = new URL(request.url()).searchParams.get('path') ?? '';
      const tree: Record<string, unknown[]> = {
        '': [
          { path: 'statement.md', kind: 'file', size: 30, upload: null },
          { path: 'task.yaml', kind: 'file', size: 120, upload: null },
          { path: 'tests', kind: 'directory', size: null, upload: null },
        ],
        runs: [{ path: 'tests/main', kind: 'directory', size: null, upload: null }],
        'tests/main': [
          { path: 'tests/main/1', kind: 'directory', size: null, upload: null },
        ],
        'tests/main/1': [
          // A small text file's start, as the listing gives it; none for an upload.
          {
            path: 'tests/main/1/input',
            kind: 'file',
            size: 4,
            upload: null,
            start: '1 2',
          },
          {
            path: 'tests/main/1/answer',
            kind: 'file',
            size: 2,
            upload: null,
            start: '3',
          },
          {
            path: 'tests/main/1/expected',
            kind: 'file',
            size: 130,
            upload: { size: 10_485_760, digest: 'ab'.repeat(32) },
            start: null,
          },
        ],
      };
      return json(route, tree[folder] ?? []);
    }
    if (path === `${task}/files/${encodeURIComponent('tests/main/1/expected')}`) {
      // An upload reads as its pointer, at the version that last changed it.
      return json(route, {
        path: 'tests/main/1/expected',
        encoding: 'utf-8',
        content: 'version https://git-lfs.github.com/spec/v1\n',
        token: 'token-expected',
        upload: { size: 10_485_760, digest: 'ab'.repeat(32) },
        version: UPLOADED_AT,
      });
    }
    if (path.startsWith(`${task}/files/tests`)) {
      // A run's file, its path one segment of the address, its slashes encoded.
      const at = decodeURIComponent(path.slice(`${task}/files/`.length));
      return json(route, {
        path: at,
        encoding: 'utf-8',
        content: at.endsWith('/input') ? '1 2\n' : '3\n',
        token: `token-${at}`,
        upload: null,
        version: '3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d',
      });
    }
    if (path === `${task}/files/statement.md`) {
      return json(route, {
        path: 'statement.md',
        encoding: 'utf-8',
        content: state.statement,
        token: `token-${String(state.statementSaves + 1)}`,
        upload: null,
        version: '3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d',
      });
    }
    return route.fulfill({ status: 404, body: 'not stubbed' });
  });

  return state;
}
