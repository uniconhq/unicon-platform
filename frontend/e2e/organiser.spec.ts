import { specCatalogue } from '../src/test/catalogue';
import { requestOf } from '../src/test/task-values';
import { expect, test, type Locator, type Page, type Route } from '@playwright/test';
import type { components } from '../src/api/schema';
import {
  contestValuesOf,
  formulaChecks,
  settingsOf,
  taskRequestOf,
  workflowDraftOf,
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
const CLASSIC = `inputs:
  submission: {type: file, title: Solution}
  language: {type: enum, options: [c, cpp, java, kotlin, python, javascript, typescript, csharp, rust, r, ruby], title: Language}
  time_limit: {type: number, title: Time limit, unit: seconds, help: The CPU time the program may use on each run.}
  memory_limit: {type: number, title: Memory limit, unit: MB}
steps: []
`;

/**
 * The organiser path against the dev server with the API stubbed, so it needs
 * no backend: make an org and land on its page, walk down to a task, open a
 * file and save it, and see the publication number the save answers with,
 * with the focus on that answer.
 * The stub keeps just enough state for each answer to follow from the last.
 */
async function stubOrganiserApi(page: Page) {
  const state = {
    orgMade: false,
    contestMade: true,
    taskMade: true,
    /** Whether sum's statement is more than its starter's placeholder. */
    statementWritten: true,
    published: 1,
    saved: null as unknown,
    contestYaml:
      'name: Spring 2026\nstart: 2030-10-01T09:00:00Z\nend: 2030-10-01T14:00:00Z\nstate: draft\nvisibility: signed-in\ntasks:\n  - id: sum\n',
    /** The contest's settings as last saved, or none while `contestYaml` holds them. */
    contestValues: null as Record<string, unknown> | null,
    contestSaves: 0,
    /** The task's request as last saved. */
    taskRequest: requestOf(
      'name: Sum\nworkflow: unicon/classic@v6\ninputs:\n  submission: {entrant: {label: Your solution}}\n  language: {entrant: {options: [python]}}\n  time_limit: 2\n  memory_limit: 256\n',
    ),
    taskSaves: [] as unknown[],
    /** How many gradings failed and wait, as the queue counts them. */
    failed: 0,
    /** The feed's queries, each as the page asked it. */
    feedAsked: [] as string[],
  };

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
    },
    draft: false,
    errors: [],
    statement_written: true,
    head_statement_written: true,
    missing: [],
    toolchains: {},
    results: { released: false, history: [] },
    may: ADMIN_MAY,
  });

  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(body),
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
          entrant: null,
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
        `${contest}/organise/entrants`,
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
      state.taskSaves.push(body);
      if (body.request) state.taskRequest = body.request.request;
      const statement = body.changes.find((change) => change.path === 'statement.md');
      if (statement !== undefined) {
        state.saved = statement;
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
          reading: ['Nothing entrants read changes.'],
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
        content: 'Write the sum.\n',
        token: `token-${String(state.published)}`,
        upload: null,
        version: '3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d',
      });
    }
    return route.fulfill({ status: 404, body: 'not stubbed' });
  });

  return state;
}

test('an organiser makes an org, walks to a task and publishes its statement', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  await page.goto('/orgs');

  await expect(page.getByText('You do not have a role at any org yet.')).toBeVisible();
  await page.getByRole('button', { name: 'New org' }).click();

  const form = page.getByRole('form', { name: 'New org' });
  await form.getByRole('textbox', { name: /^Name/ }).fill('acme');
  await form.getByRole('button', { name: 'Create org' }).click();

  await expect(page).toHaveURL(/\/orgs\/acme$/, { timeout: 10_000 });
  await expect(page.getByRole('heading', { name: 'acme', level: 1 })).toBeVisible();
  await page
    .getByRole('list', { name: 'Contests' })
    .getByRole('link', { name: 'spring' })
    .click();
  await expect(
    page.getByRole('heading', { name: 'Spring 2026', level: 1 }),
  ).toBeVisible();
  await page
    .getByRole('list', { name: 'Tasks' })
    .getByRole('link', { name: 'A · sum' })
    .click();

  const standing = page.getByLabel('Where the task stands');
  await expect(standing).toContainText('Entrants are graded on publication 1');
  const trail = page.getByRole('navigation', { name: 'Breadcrumb' });
  await trail
    .getByRole('button', { name: / menu$/ })
    .last()
    .click();
  const menu = page.getByRole('menu');
  // A task has no Files page: each file is changed on its own card.
  await expect(menu.getByRole('menuitem', { name: 'Files' })).toHaveCount(0);
  await menu.getByRole('menuitem', { name: 'Statement' }).click();

  await page
    .getByRole('textbox', { name: 'Statement source' })
    .fill('Write the sum of two.\n');
  await page.getByRole('button', { name: 'Save statement' }).click();

  const outcome = page.getByRole('status').filter({
    hasText: 'Saved and published as publication 2.',
  });
  await expect(outcome).toBeVisible();
  expect(state.saved).toMatchObject({
    content: 'Write the sum of two.\n',
    token: 'token-1',
  });
  await expect(standing).toContainText('Entrants are graded on publication 2');

  await trail.getByRole('link', { name: 'Home', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Orgs' })).toContainText('acme');
});

test('a contest has no Files page, and its old address is not found', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  await page.goto('/orgs/acme/contests/spring');
  const trail = page.getByRole('navigation', { name: 'Breadcrumb' });
  await trail
    .getByRole('button', { name: / menu$/ })
    .last()
    .click();
  const menu = page.getByRole('menu');
  await expect(menu.getByRole('menuitem', { name: 'Settings' })).toBeVisible();
  await expect(menu.getByRole('menuitem', { name: 'Files' })).toHaveCount(0);

  await page.goto('/orgs/acme/contests/spring/files?file=contest.yaml');
  await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible();
});

test('the field a save was asked for in has the keyboard again once the question is cancelled', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  await page.route('**/api/v1/orgs/*/contests/*/settings', (route) =>
    route.request().method() === 'PUT'
      ? route.fulfill({
          status: 409,
          contentType: 'application/problem+json',
          json: {
            code: 'confirmation_required',
            title: 'Confirm the change',
            status: 409,
            detail: 'The contest is running. Save it?',
            changes: [],
            asked: 'v0:1',
          },
        })
      : route.fallback(),
  );
  await page.goto('/orgs/acme/contests/spring/settings');
  const name = page.getByRole('textbox', { name: 'Name', exact: true });
  await name.fill('Spring again');
  await name.press('Enter');
  const cancel = page.getByRole('button', { name: 'Cancel' });
  await expect(cancel).toBeVisible();
  await expect(name).toBeDisabled();

  await cancel.click();
  await expect(name).toBeFocused();
});

test('Escape asks before a task’s timeline closes with a change not saved, and again takes the question back', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  await page.goto('/orgs/acme/contests/spring');
  const change = page.getByRole('button', { name: /^Change A · .* in this contest$/ });
  await change.click();
  const timeline = page.getByRole('dialog', { name: /^A · .* in this contest$/ });
  const due = timeline.getByRole('radiogroup', { name: 'Due' });
  await due.getByRole('radio', { name: 'At a time' }).check();

  await page.keyboard.press('Escape');
  const question = page.getByRole('dialog', { name: 'Close without saving?' });
  await expect(question.getByRole('button', { name: 'Stay' })).toBeVisible();
  // Longer than a dialog takes to go.
  await page.waitForTimeout(500);
  await expect(question).toBeVisible();

  await page.keyboard.press('Escape');
  await expect(question).toHaveCount(0);
  await expect(due.getByRole('radio', { name: 'At a time' })).toBeChecked();
  await expect(timeline).toBeVisible();

  await page.keyboard.press('Escape');
  await question.getByRole('button', { name: 'Close without saving' }).click();
  await expect(timeline).toHaveCount(0);
  await expect(change).toBeFocused();
});

test.describe('a dialog behind another', () => {
  /** On the contest's page, with "New task" open and "Find a workflow" over it. */
  async function findAWorkflow(page: Page) {
    const state = await stubOrganiserApi(page);
    state.orgMade = true;
    await page.goto('/orgs/acme/contests/spring');
    await page.getByRole('button', { name: 'New task' }).click();
    const making = page.getByRole('dialog', { name: 'New task' });
    await making.getByRole('textbox', { name: /^Name/ }).fill('max');
    const choose = making.getByRole('button', { name: 'Choose a workflow' });
    await choose.click();
    const finding = page.getByRole('dialog', { name: 'Find a workflow' });
    await expect(finding.getByRole('textbox')).toBeVisible();
    return { making, choose, finding };
  }

  for (const [how, close] of [
    [
      'a workflow is chosen',
      (finding: Locator) =>
        finding.getByRole('button', { name: 'Choose unicon/classic' }).click(),
    ],
    ['Escape', (finding: Locator) => finding.page().keyboard.press('Escape')],
    [
      'Close',
      (finding: Locator) => finding.getByRole('button', { name: 'Close' }).click(),
    ],
  ] as const) {
    test(`shows and takes clicks again after ${how}, with the focus where it was`, async ({
      page,
    }) => {
      const { making, choose, finding } = await findAWorkflow(page);
      await close(finding);

      await expect(finding).toHaveCount(0);
      await expect(making).toHaveCSS('opacity', '1');
      await expect(choose).toBeFocused();
      await making.getByRole('button', { name: 'Cancel' }).click();
      await expect(making).toHaveCount(0);
      await expect(page.getByRole('button', { name: 'New task' })).toBeFocused();
    });
  }

  test('is there again after a session that ended is back', async ({ page }) => {
    const state = await stubOrganiserApi(page);
    state.orgMade = true;
    await page.goto('/orgs/acme/contests/spring');
    await page.route('**/api/v1/orgs/acme/contests/spring/tasks', (route) =>
      route.request().method() === 'POST'
        ? route.fulfill({
            status: 401,
            contentType: 'application/problem+json',
            json: { code: 'unauthenticated', title: 'Sign in', status: 401 },
          })
        : route.fallback(),
    );
    await page.getByRole('button', { name: 'New task' }).click();
    const making = page.getByRole('dialog', { name: 'New task' });
    await making.getByRole('textbox', { name: /^Name/ }).fill('max');
    await making.getByRole('button', { name: 'Create task' }).click();
    const ended = page.getByRole('dialog', { name: 'Your session ended' });
    await expect(ended.getByRole('link', { name: 'Sign in again' })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(ended).toBeVisible();

    await comeBack(page);
    await expect(ended).toHaveCount(0);
    await expect(making.getByRole('textbox', { name: /^Name/ })).toHaveValue('max');
    await making.getByRole('button', { name: 'Cancel' }).click();
    await expect(making).toHaveCount(0);
  });

  test('is there again after Stay, and leaves nothing behind once left', async ({
    page,
  }) => {
    const state = await stubOrganiserApi(page);
    state.orgMade = true;
    await page.goto('/orgs/acme');
    await page
      .getByRole('list', { name: 'Contests' })
      .getByRole('link', { name: 'spring' })
      .click();
    await page.getByRole('button', { name: /^Change A · .* in this contest$/ }).click();
    const timeline = page.getByRole('dialog', { name: /^A · .* in this contest$/ });
    const atATime = timeline
      .getByRole('radiogroup', { name: 'Due' })
      .getByRole('radio', { name: 'At a time' });
    await atATime.check();

    await page.goBack();
    const leaving = page.getByRole('dialog', { name: 'Leave without saving?' });
    await leaving.getByRole('button', { name: 'Stay' }).click();
    await expect(leaving).toHaveCount(0);
    await expect(timeline).toHaveCSS('opacity', '1');
    await expect(atATime).toBeFocused();

    await page.goBack();
    await leaving.getByRole('button', { name: 'Leave without saving' }).click();
    await expect(page).toHaveURL(/\/orgs\/acme$/);
    await page.getByRole('button', { name: 'New contest' }).click();
    const making = page.getByRole('dialog', { name: 'New contest' });
    await making.getByRole('button', { name: 'Cancel' }).click();
    await expect(making).toHaveCount(0);
  });

  test('gives way to the one that says somebody else signed in', async ({ page }) => {
    await findAWorkflow(page);
    await page.route('**/api/v1/me', (route) =>
      route.fulfill({
        json: {
          user: { id: 8, username: 'priya', name: '', avatar_url: null, email: null },
          roles: [],
          orgs: [],
          contests: [],
          tasks: [],
          workflow_owners: [],
          degraded: false,
        } satisfies Schemas['Me'],
      }),
    );
    await comeBack(page);
    const other = page.getByRole('dialog', { name: 'This page was opened for kenny' });
    await expect(page.getByRole('dialog')).toHaveCount(1);
    await other.getByRole('button', { name: 'Reload the page' }).click();
    await expect(other).toHaveCount(0);
  });
});

/** The person comes back to the tab, as from another where they signed in. */
async function comeBack(page: Page) {
  await page.evaluate("window.dispatchEvent(new Event('visibilitychange'))");
}

test('an organiser opens a contest once nothing keeps it from opening', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  await page.goto('/orgs/acme/contests/spring');

  await expect(page.getByLabel('The settings')).toContainText(
    'Who sees itAnyone signed in',
  );
  const status = page.getByRole('region', { name: 'Status' });
  await expect(status).toContainText('Nothing keeps it from opening.');
  await status.getByRole('button', { name: 'Open the contest' }).click();

  const dialog = page.getByRole('dialog', { name: 'Open the contest?' });
  await expect(dialog).toContainText('Anyone signed in can see it.');
  await expect(dialog).toContainText('Registration opens now.');
  await dialog.getByRole('button', { name: 'Open the contest' }).click();

  await expect(status.getByRole('button', { name: 'Back to draft' })).toBeVisible();
  expect(state.contestValues).toMatchObject({ state: 'published' });
});

test('an organiser makes a contest and a task that runs a workflow, and opens each', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  Object.assign(state, { orgMade: true, contestMade: false, taskMade: false });
  await page.goto('/orgs/acme');

  const contests = page.getByRole('region', { name: 'Contests' });
  await expect(contests).toContainText('No contests yet.');
  await contests.getByRole('button', { name: 'New contest' }).click();
  const contest = page.getByRole('dialog', { name: 'New contest' });
  await contest.getByRole('textbox', { name: /^Name/ }).fill('spring');
  await contest.getByRole('button', { name: 'Create contest' }).click();
  await expect(contest).toHaveCount(0);
  await contests.getByRole('link', { name: 'spring' }).click();

  const tasks = page.getByRole('region', { name: 'Tasks', exact: true });
  await expect(tasks).toContainText('No tasks yet.');
  await tasks.getByRole('button', { name: 'New task' }).click();
  const task = page.getByRole('dialog', { name: 'New task' });
  await task.getByRole('textbox', { name: /^Name/ }).fill('sum');
  await task.getByRole('button', { name: 'Choose a workflow' }).click();
  await page.getByRole('button', { name: 'Choose unicon/classic' }).click();
  await expect(task).toContainText('unicon/classic@v6');
  await task.getByRole('button', { name: 'Create task' }).click();
  await expect(task).toHaveCount(0);
  const [first] = state.taskSaves as Schemas['SaveRequest'][];
  expect(first?.request?.request).toMatchObject({ workflow: 'unicon/classic@v6' });

  await tasks.getByRole('link', { name: 'A · sum' }).click();
  await expect(page.getByRole('region', { name: 'Inputs' })).toBeVisible();
});

test('an organiser writes the statement a contest waits for, and opens the contest', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  Object.assign(state, { orgMade: true, statementWritten: false });
  await page.goto('/orgs/acme/contests/spring');

  const status = page.getByRole('region', { name: 'Status' });
  const open = status.getByRole('button', { name: 'Open the contest' });
  await expect(open).toBeDisabled();
  await status
    .getByRole('link', { name: 'A · sum: its statement is not written yet.' })
    .click();
  await page.getByRole('textbox', { name: 'Statement source' }).fill('Add them.\n');
  await page.getByRole('button', { name: 'Save statement' }).click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Saved and published' }),
  ).toBeVisible();

  await page
    .getByRole('navigation', { name: 'Breadcrumb' })
    .getByRole('link', { name: 'spring' })
    .click();
  await open.click();
  const asked = page.getByRole('dialog', { name: 'Open the contest?' });
  await asked.getByRole('button', { name: 'Open the contest' }).click();
  await expect(asked).toHaveCount(0);
  await expect(status.getByRole('button', { name: 'Back to draft' })).toBeVisible();
  expect(state.contestValues).toMatchObject({ state: 'published' });
});

test('an organiser sets a task up on its cards and saves them in one save', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  await page.goto('/orgs/acme/contests/spring/tasks/sum');

  const inputs = page.getByRole('region', { name: 'Inputs' });
  const limit = inputs
    .getByRole('group', { name: 'Time limit (seconds)' })
    .getByRole('textbox', { name: /^Time limit/ });
  await expect(limit).toHaveValue('2');
  await limit.fill('3');
  await expect(page.getByRole('region', { name: 'Runs' })).toContainText(
    'A submission runs once, since nothing changes from run to run.',
  );

  const bar = page.getByRole('region', { name: 'Save the task' });
  await expect(bar.getByRole('list', { name: 'What changed' })).toContainText(
    'Inputs: Time limit (seconds)',
  );
  await bar.getByRole('button', { name: 'Save' }).click();

  const answer = bar.getByRole('status');
  await expect(answer).toContainText('Saved and published as publication 2.');
  await expect(answer.getByRole('list', { name: 'Runs again' })).toContainText(
    'The time limit changes.',
  );
  await expect(answer).not.toContainText('It changes how the task grades');
  const [saved] = state.taskSaves as Schemas['SaveRequest'][];
  expect(saved?.changes).toEqual([]);
  expect(saved?.request?.request).toMatchObject({ inputs: { time_limit: 3 } });
});

test('an organiser follows the failed gradings from the contest page', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  state.failed = 2;
  await page.goto('/orgs/acme/contests/spring');

  const failed = page.getByRole('region', { name: 'Failed gradings' });
  await expect(failed).toContainText("2 gradings failed on Unicon's side.");
  await failed.getByRole('link', { name: 'Show the failed gradings' }).click();

  await expect(page).toHaveURL(/\/gradings\?status=system_error&latest=true$/);
  await expect(
    page.getByRole('checkbox', { name: 'Latest attempts only' }),
  ).toBeChecked();
  await expect(page.getByRole('group', { name: 'Failed gradings' })).toContainText(
    '2 gradings failed on Unicon’s side.',
  );
  await expect(page.getByText('No grading matches these filters.')).toBeVisible();
  expect(state.feedAsked).toContain('status=system_error&latest=true');
});

test('an organiser reads how many submissions a task takes', async ({ page }) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  await page.goto('/orgs/acme/contests/spring/tasks/sum');

  const submissions = page.getByRole('region', { name: 'Submissions' });
  await expect(
    submissions.getByRole('textbox', { name: 'Most submissions' }),
  ).toHaveValue('');
  await expect(submissions).toContainText(
    'How many times each entrant may submit, and how often.',
  );
  await expect(
    submissions.getByRole('textbox', { name: 'Most submissions' }),
  ).toHaveAttribute('placeholder', '50');
});

test('an organiser ticks the named runs of a group and keeps its shown runs on rename', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  state.taskRequest = {
    ...state.taskRequest,
    ...requestOf(`runs:
  - {input: samples/1.in}
  - {input: small/1.in}
scoring:
  groups:
    samples: {input: samples/1.in}
  show:
    always:
      runs: [{of: samples, fields: [verdict]}]
`),
  };
  // The workflow gives each run a verdict, an outcome with its words' colours.
  await page.route('**/api/v1/workflows/unicon/classic/versions/v6/box*', (route) =>
    route.fulfill({
      json: {
        newer_version: null,
        description: null,
        inputs: [],
        outputs: [
          {
            name: 'verdict',
            type: 'outcome',
            kind: 'text',
            once: false,
            title: null,
            unit: null,
            better: null,
            at_least: null,
            at_most: null,
            outcomes: { accepted: 'green', wrong_answer: 'red' },
          },
        ],
      } satisfies Schemas['WorkflowBox'],
    }),
  );
  await page.goto('/orgs/acme/contests/spring/tasks/sum');
  const groups = page.getByRole('table', { name: 'Groups', exact: true });
  await groups
    .getByRole('checkbox', { name: 'small/1.in in samples', exact: true })
    .check();
  await expect(
    groups.getByRole('checkbox', { name: 'samples/1.in in samples', exact: true }),
  ).toBeChecked();
  await groups
    .getByRole('textbox', { name: 'Name of samples', exact: true })
    .fill('tests');
  await groups
    .getByRole('textbox', { name: 'Name of tests', exact: true })
    .press('Tab');
  const shown = page.getByRole('table', { name: 'What entrants see', exact: true });
  await expect(
    shown
      .getByRole('rowgroup', { name: 'Runs: tests', exact: true })
      .getByRole('combobox', { name: 'Runs of', exact: true }),
  ).toHaveValue('tests');
  await expect(
    shown.getByRole('checkbox', { name: 'verdict of tests, Always', exact: true }),
  ).toBeChecked();
  const preview = page.getByRole('region', { name: "An entrant's page", exact: true });
  await expect(preview.getByRole('region', { name: 'Group tests' })).toContainText(
    'Run 1',
  );
  // At a phone's width the grid and the preview keep within the page.
  await page.setViewportSize({ width: 375, height: 800 });
  await expect(preview).toBeVisible();
  await expect(
    shown.getByRole('columnheader', { name: 'After release' }),
  ).toBeVisible();
  expect(
    await page
      .locator('html')
      .evaluate((el: { scrollWidth: number }) => el.scrollWidth),
  ).toBeLessThanOrEqual(375);
});

test('the result flow goes to a value’s only formula and reads its shown setting', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  state.taskRequest = {
    ...state.taskRequest,
    ...requestOf(`runs:
  - {input: sample.in}
scoring:
  groups: {samples: {input: sample.in}}
  values: {points: 1}
`),
  };
  await page.goto('/orgs/acme/contests/spring/tasks/sum');
  const result = page.getByRole('list', { name: 'Result', exact: true });
  await expect(result.getByText('points', { exact: true })).toBeVisible();
  await expect(result.getByText('samples', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'points number', exact: true }).click();
  await expect(
    page.getByRole('textbox', { name: 'points', exact: true }),
  ).toBeFocused();
  await expect(page.getByRole('textbox', { name: 'points', exact: true })).toHaveCount(
    1,
  );
  // Leaving the formula closes its tray, which moves the grid up the page.
  await page.getByRole('heading', { name: 'What entrants see', exact: true }).click();
  await page
    .getByRole('table', { name: 'What entrants see', exact: true })
    .getByRole('checkbox', { name: 'points, After the deadline', exact: true })
    .check();
  await expect(
    result.getByRole('listitem').filter({ hasText: /^points/ }),
  ).toContainText('After the deadline');
  await expect(page.locator('[data-show-part="points"]')).toHaveCount(1);
  await page.getByRole('button', { name: 'samples group', exact: true }).click();
  await expect(page.locator('[id="group-samples"]')).toHaveAttribute(
    'data-marked',
    'true',
  );
});

test('the Runs card pairs files and lines up its cells', async ({ page }) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  state.taskRequest = {
    ...state.taskRequest,
    ...requestOf('runs:\n  - {input: "", answer: ""}\n'),
  };
  await page.route(
    // Each cell's file is written in its row's own folder, new to the task.
    /\/api\/v1\/orgs\/acme\/contests\/spring\/tasks\/sum\/files\/runs(\/|%2F)1(\/|%2F)(input|answer)(\/|%2F)1\.(in|ans)$/,
    (route) =>
      route.fulfill({
        status: 404,
        contentType: 'application/problem+json',
        body: JSON.stringify({
          type: 'about:blank',
          title: 'Not found',
          status: 404,
          detail: 'not_found',
          code: 'not_found',
        }),
      }),
  );
  await page.route(
    '**/api/v1/orgs/acme/contests/spring/tasks/sum/workflow-form',
    (route) =>
      route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          workflow: 'unicon/classic@v6',
          newer: null,
          problem: null,
          yanked: null,
          text_values: [],
          value_words: {},
          limits: { max: 50, count: 1, per: 30 },
          inputs: ['input', 'answer'].map((id) => ({
            id,
            type: 'file',
            title: id,
            help: null,
            unit: null,
            options: null,
            optional: false,
          })),
        }),
      }),
  );
  await page.route('**/api/v1/workflows/unicon/classic/versions/v6', (route) =>
    route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify(
        workflowVersionOf(
          CLASSIC.replace('inputs:\n', 'inputs:\n  input: file\n  answer: file\n'),
        ),
      ),
    }),
  );
  await page.goto('/orgs/acme/contests/spring/tasks/sum');
  const runs = page.getByRole('region', { name: 'Runs', exact: true });
  await runs.getByLabel('Batch add', { exact: true }).setInputFiles([
    { name: '1.in', mimeType: 'text/plain', buffer: Buffer.from('1') },
    { name: '1.ans', mimeType: 'text/plain', buffer: Buffer.from('2') },
  ]);
  await runs.getByRole('button', { name: 'Add these', exact: true }).click();
  await expect(runs.getByText('New', { exact: true })).toHaveCount(2);
  const cells = await runs
    .getByRole('table', { name: 'Runs', exact: true })
    .locator('tbody tr')
    .first()
    .locator('td')
    .evaluateAll((cells: { getBoundingClientRect: () => { height: number } }[]) =>
      cells.map((cell) => cell.getBoundingClientRect().height),
    );
  expect(Math.max(...cells) - Math.min(...cells)).toBeLessThan(1);
  expect(Math.max(...cells)).toBeLessThanOrEqual(45);
});

test('a new workflow asks only for its owner and name and opens an empty draft', async ({
  page,
}) => {
  await stubOrganiserApi(page);
  const message = 'A workflow needs at least one step. Add one from the tray.';
  let made: unknown = null;
  await page.route('**/api/v1/workflows', async (route) => {
    if (route.request().method() === 'POST') {
      made = route.request().postDataJSON();
      return route.fulfill({ status: 201, json: { owner: 'kenny', name: 'empty' } });
    }
    return route.fulfill({ json: [] });
  });
  await page.route('**/api/v1/workflows/kenny/empty', (route) =>
    route.fulfill({
      json: {
        owner: 'kenny',
        name: 'empty',
        versions: [],
        editable: true,
        description: '',
        yanked: {},
      },
    }),
  );
  await page.route('**/api/v1/workflows/kenny/empty/draft', (route) =>
    route.fulfill({ json: workflowDraftOf('steps: []\n', 'empty-token') }),
  );
  await page.route('**/api/v1/workflows/kenny/empty/tree**', (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route('**/api/v1/workflows/check', (route) =>
    route.fulfill({ json: { problems: [{ path: ['steps'], message }] } }),
  );
  await page.goto('/workflows');
  await page.getByRole('button', { name: 'New workflow', exact: true }).click();
  const form = page.getByRole('form', { name: 'New workflow' });
  await expect(form.getByRole('combobox')).toHaveCount(1);
  await expect(form.getByRole('textbox')).toHaveCount(1);
  await expect(form.getByRole('radio')).toHaveCount(0);
  await form.getByRole('textbox', { name: /Name/ }).fill('empty');
  await form.getByRole('button', { name: 'Create workflow' }).click();
  await expect(page).toHaveURL(/\/workflows\/kenny\/empty$/);
  await expect(page.getByText(message, { exact: false })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Add to the workflow' })).toBeVisible();
  await expect(page.getByRole('group', { name: /^Step / })).toHaveCount(0);
  expect(made).toEqual({ owner: 'kenny', name: 'empty' });
});

test('long run paths and report titles stay within the page and their Result rows', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  const path = `tests/${'z'.repeat(240)}/1.in`;
  state.taskRequest = requestOf(
    `name: Islands\nworkflow: unicon/classic@v6\nruns:\n  - {input: ${path}}\nscoring:\n  groups: {samples: {input: ${path}}}\n`,
  );
  const outputs = Array.from({ length: 12 }, (_, index) => ({
    name: `out_${index}`,
    title: `Detailed report number ${index} from the program being tested`,
    type: 'number',
    unit: 'seconds',
    better: null,
    at_least: null,
    at_most: null,
  }));
  await page.route(
    '**/api/v1/orgs/acme/contests/spring/tasks/sum/workflow-form',
    (route) =>
      route.fulfill({
        json: {
          workflow: 'unicon/classic@v6',
          newer: null,
          problem: null,
          yanked: null,
          text_values: [],
          value_words: {},
          limits: { max: 50, count: 1, per: 30 },
          inputs: [
            {
              id: 'input',
              type: 'file',
              title: 'Input',
              help: null,
              unit: null,
              options: null,
              optional: false,
            },
          ],
        },
      }),
  );
  await page.route('**/api/v1/workflows/unicon/classic/versions/v6', (route) =>
    route.fulfill({
      json: workflowVersionOf(
        'inputs: {input: file}\nsteps: []\noutputs:\n' +
          outputs
            .map(
              (output) =>
                `  ${output.name}: {from: 1, title: ${output.title}, unit: seconds}`,
            )
            .join('\n'),
      ),
    }),
  );
  await page.route('**/api/v1/workflows/unicon/classic/versions/v6/box*', (route) =>
    route.fulfill({
      json: { inputs: [], outputs, newer_version: null, description: null },
    }),
  );
  await page.setViewportSize({ width: 760, height: 1000 });
  await page.goto('/orgs/acme/contests/spring/tasks/sum');
  await expect(page.getByRole('table', { name: 'A sample result' })).toBeVisible();
  expect(
    await page
      .locator('html')
      .evaluate((el: { scrollWidth: number }) => el.scrollWidth),
  ).toBeLessThanOrEqual(760);
  const result = page.getByRole('list', { name: 'Result', exact: true });
  const detail = result.locator('[class*="resultParts"]').first();
  await expect(detail).toBeVisible();
  const sizes = await detail.evaluate(
    (el: {
      getBoundingClientRect: () => { bottom: number };
      parentElement: { getBoundingClientRect: () => { bottom: number } } | null;
    }) => ({
      detail: el.getBoundingClientRect().bottom,
      row: el.parentElement?.getBoundingClientRect().bottom ?? 0,
    }),
  );
  expect(sizes.detail).toBeLessThanOrEqual(sizes.row);
  await detail.focus();
  await detail.press('Space');
  await expect
    .poll(() => detail.evaluate((element: { scrollTop: number }) => element.scrollTop))
    .toBeGreaterThan(0);
});

test('Islands explains formula shapes and inserts a tile without offering its own value', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  state.taskRequest = {
    ...state.taskRequest,
    name: 'Islands',
    ...requestOf(`runs:
  - {input: small/1.in}
  - {input: small/2.in}
  - {input: small/3.in}
scoring:
  groups: {small: {input: [small/1.in, small/2.in, small/3.in]}}
  values: {points: 1}
`),
  };
  await page.route('**/api/v1/workflows/unicon/classic/versions/v6', (route) =>
    route.fulfill({
      json: workflowVersionOf(CLASSIC + 'outputs: {score: 1, time_ms: 1}\n'),
    }),
  );
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/orgs/acme/contests/spring/tasks/sum');
  const card = page.getByRole('group', { name: 'Value points', exact: true });
  const line = card.getByRole('textbox', { name: 'points', exact: true });
  await line.click();
  await expect(
    card.getByRole('button', { name: 'points one number', exact: true }),
  ).toHaveCount(0);
  await expect(
    card.getByRole('button', { name: 'small a group · 3 runs', exact: true }),
  ).toBeVisible();
  await line.press('Home');
  const tile = card.getByRole('button', {
    name: 'sum(…) numbers → one number',
    exact: true,
  });
  await tile.hover();
  const help = page.getByRole('tooltip');
  await expect(help).toContainText("a column summed over a group's runs");
  await expect(help).toContainText('Takes');
  await expect(help).toContainText('Gives');
  const bounds = await help.boundingBox();
  const lineBounds = await line.boundingBox();
  expect(bounds!.y).toBeGreaterThanOrEqual(lineBounds!.y + lineBounds!.height);
  await expect(line).toBeFocused();
  await line.press('Escape');
  await expect(help).toHaveCount(0);
  await line.hover();
  await tile.hover();
  await expect(help).toBeVisible();
  for (const text of await card.locator('[class*="paletteItem"]').all()) {
    expect(
      await text.evaluate(
        (element: { scrollWidth: number; clientWidth: number }) =>
          element.scrollWidth <= element.clientWidth,
      ),
    ).toBe(true);
  }
  await tile.focus();
  await expect(help).toBeVisible();
  await expect(tile).toBeFocused();
  await tile.press('Escape');
  await expect(help).toHaveCount(0);
  await tile.click();
  await expect(line).toHaveText('sum()1');
  await line.fill('');
  await expect(card.getByText('empty', { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 420 });
  const min = card.getByRole('button', {
    name: 'min(…) numbers → one number',
    exact: true,
  });
  await min.scrollIntoViewIfNeeded();
  await min.evaluate(
    (element: {
      getBoundingClientRect: () => { bottom: number };
      ownerDocument: {
        defaultView: {
          innerHeight: number;
          scrollBy: (x: number, y: number) => void;
        } | null;
      };
    }) => {
      const view = element.ownerDocument.defaultView;
      if (view !== null)
        view.scrollBy(
          0,
          element.getBoundingClientRect().bottom - view.innerHeight + 12,
        );
    },
  );
  await min.hover();
  await expect(help).toBeVisible();
  expect((await help.boundingBox())!.height).toBeGreaterThan(200);
  await min.focus();
  await min.press('PageDown');
  expect(
    await help.evaluate((element: { scrollTop: number }) => element.scrollTop),
  ).toBeGreaterThan(0);
  await expect(min).toBeFocused();
});

test.describe('a formula tray on a touch screen', () => {
  test.use({ hasTouch: true });
  test('the information button explains a tile and the tile inserts once', async ({
    page,
  }) => {
    const state = await stubOrganiserApi(page);
    state.orgMade = true;
    state.taskRequest = {
      ...state.taskRequest,
      ...requestOf('scoring: {values: {points: 1}}\n'),
    };
    await page.setViewportSize({ width: 760, height: 1000 });
    await page.goto('/orgs/acme/contests/spring/tasks/sum');
    const card = page.getByRole('group', { name: 'Value points', exact: true });
    const line = card.getByRole('textbox', { name: 'points', exact: true });
    await line.tap();
    const about = card.getByRole('button', { name: 'About sum(…)', exact: true });
    await expect(about).toBeVisible();
    await about.tap();
    await expect(page.getByRole('tooltip')).toContainText('Takes');
    await expect(line).toHaveText('1');
    await card
      .getByRole('button', { name: 'sum(…) numbers → one number', exact: true })
      .tap();
    await expect(line).toHaveText('1sum()');
  });
});

/** One announcement both organisers read and change, at a server that checks what each had seen. */
async function stubAnnouncement(page: Page, held: Schemas['AnnouncementText']) {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  const announcement = (): Schemas['Announcement'] => ({
    where: { org: 'acme', contest: 'spring', task: null },
    number: 1,
    ...held,
    posted_at: '2026-09-29T09:00:00Z',
    closed: false,
    answers_question: false,
    answers: null,
  });
  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({
      status,
      contentType: status === 200 ? 'application/json' : 'application/problem+json',
      body: JSON.stringify(body),
    });
  await page.route('**/api/v1/orgs/acme/contests/spring/announcements', (route) =>
    json(route, [announcement()]),
  );
  await page.route('**/api/v1/orgs/acme/contests/spring/announcements/1', (route) => {
    const { seen, ...text } = route
      .request()
      .postDataJSON() as Schemas['EditAnnouncementRequest'];
    if (seen.title !== held.title || seen.body !== held.body)
      return json(
        route,
        {
          type: 'about:blank',
          title: 'Conflict',
          status: 409,
          code: 'announcement_changed',
          detail: 'Someone changed this announcement after you opened it.',
          now: held,
        },
        409,
      );
    Object.assign(held, text);
    return json(route, announcement());
  });
}

test('two organisers edit one announcement, and the second sees the first’s before saving over it', async ({
  page: ana,
  context,
}) => {
  const ben = await context.newPage();
  const held = { title: 'Rooms', body: 'We met in B1.' };
  const announcements = '/orgs/acme/contests/spring/announcements';
  for (const page of [ana, ben]) {
    await stubAnnouncement(page, held);
    await page.goto(announcements);
    await page.getByRole('button', { name: 'Edit Rooms' }).click();
  }
  const formOf = (page: Page) => page.getByRole('form', { name: 'Save Rooms' });
  const textOf = (page: Page) => formOf(page).getByLabel(/^Text(?! now)/);

  await textOf(ben).fill('The room moved to B2.');
  await formOf(ben).getByRole('button', { name: 'Save Rooms' }).click();
  await expect(ben.getByText('The room moved to B2.')).toBeVisible();

  await textOf(ana).fill('We meet in B1.');
  await formOf(ana).getByRole('button', { name: 'Save Rooms' }).click();
  const changed = formOf(ana).getByRole('alert');
  await expect(changed).toContainText('Someone changed this announcement');
  await expect(changed).toBeFocused();
  await expect(changed.getByLabel('Text now')).toHaveValue('The room moved to B2.');
  await expect(textOf(ana)).toHaveValue('We meet in B1.');
  expect(held.body).toBe('The room moved to B2.');

  await textOf(ana).fill('The room moved to B2. We meet there.');
  await formOf(ana).getByRole('button', { name: 'Save yours over theirs' }).click();
  await expect(ana.getByText('The room moved to B2. We meet there.')).toBeVisible();
  await expect(formOf(ana)).toHaveCount(0);
  expect(held.body).toBe('The room moved to B2. We meet there.');
});

test('a manager adds one machine and switches between its two commands', async ({
  page,
}) => {
  const state = await stubOrganiserApi(page);
  state.orgMade = true;
  const commands = {
    standard: 'docker run --detach --name unicon-machine unicon/machine',
    strict: 'sudo python3 setup.py setup --server https://unicon.example',
  };
  const listed: Schemas['OrgMachine'][] = [
    {
      id: 1,
      name: 'Lab PC 1',
      online: true,
      kind: 'standard',
      spec: {
        memory_mb: 7812,
        cores: 4,
        disk_gb: 38,
        gpus: 0,
        gpu_memory_mb: 0,
        cuda: 0,
      },
      problem: null,
      update: `docker pull unicon/machine\ndocker rm --force unicon-machine\n${commands.standard} ${'--env A=1 '.repeat(20)}`,
    },
  ];
  let added = 0;
  await page.route('**/api/v1/orgs/acme/machines', (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: listed });
    added += 1;
    const { name } = route.request().postDataJSON() as { name: string };
    listed.push({
      id: 2,
      name,
      online: false,
      kind: null,
      spec: null,
      problem: null,
      update: null,
    });
    return route.fulfill({
      status: 201,
      json: { id: 2, name, commands, token: 'tok-2' } satisfies Schemas['NewMachine'],
    });
  });
  await page.goto('/orgs/acme/machines');

  await expect(page.getByRole('radio', { name: /^Standard/ })).toBeChecked();
  await page.getByRole('textbox', { name: 'Name' }).fill('Lab PC 2');
  await page.getByRole('button', { name: 'Add machine' }).click();
  await expect(page.getByLabel('Command')).toHaveText(commands.standard);

  await page.getByText(/^Strict:/).click();
  await expect(page.getByLabel('Command')).toHaveText(commands.strict);
  await expect(page.getByLabel('Token')).toHaveText('tok-2');
  await page.getByText(/^Standard:/).click();
  await expect(page.getByLabel('Command')).toHaveText(commands.standard);
  expect(added).toBe(1);

  await expect(page.getByRole('row', { name: /^Lab PC 1/ })).toContainText(
    'Out of date',
  );
  // The long line scrolls inside itself: the table stays as wide as its card.
  expect(
    await page
      .getByRole('table')
      .evaluate(
        (table: { scrollWidth: number; parentElement: { clientWidth: number } }) =>
          table.scrollWidth <= table.parentElement.clientWidth,
      ),
  ).toBe(true);
});
