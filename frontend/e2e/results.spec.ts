import { expect, test, type Page, type Route } from '@playwright/test';
import type { components } from '../src/api/schema';

type Schemas = components['schemas'];

/**
 * A task manager marks a counted submission, releases results, ends a freeze,
 * and reads a regrade's row moving. The API is stubbed.
 */

/** What a contest's manager may do there and at its tasks, as the server says. */
const MANAGER_MAY: Schemas['PlaceMay'] = {
  manage: true,
  edit_admin_settings: false,
  locked_keys: ['name', 'submissions'],
  see_people: true,
  manage_people: true,
  give_admin: false,
};

const TASK = {
  draft: false,
  errors: [],
  head: 'v1',
  head_statement_written: true,
  missing: [],
  toolchains: {},
  latest: null,
  statement_written: true,
  results: {
    released: false,
    history: [] as Schemas['Results']['history'],
  },
  may: MANAGER_MAY,
} satisfies Schemas['TaskState'];

/** Spring, as the manager reads it. */
const SPRING = {
  name: 'spring',
  state: 'published',
  start: '2026-10-01T09:00:00Z',
  end: '2026-10-01T14:00:00Z',
  may: {
    ...MANAGER_MAY,
    locked_keys: ['name', 'description', 'state', 'visibility', 'registration'],
  },
} satisfies Schemas['ListedContest'];

function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });
}

async function stub(page: Page) {
  const state = { marked: false, released: false, frozen: true };
  await page.route('**/api/v1/**', (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/workflow-form')) {
      return json(route, {
        inputs: [],
        newer: null,
        problem: null,
        workflow: null,
        yanked: null,
        text_values: [],
        value_words: {},
        limits: { max: 50, count: 1, per: 30 },
      } satisfies Schemas['WorkflowForm']);
    }
    // The org's contests are the ones the manager holds a role in.
    if (path === '/api/v1/orgs/acme/contests') return json(route, [SPRING]);
    if (path === '/api/v1/orgs/acme/contests/spring') return json(route, SPRING);
    if (path.includes('/regrades/')) {
      return json(route, {
        id: 'r1',
        cause: 'save',
        publication: 2,
        total: 1,
        running: 0,
        failed: 0,
        unread: 0,
        more_changed: 0,
        changed: [],
        leaderboards: [
          {
            leaderboard: 'gradebook',
            title: 'Gradebook',
            unread: false,
            headers: [],
            sort: [],
            rows: [
              {
                contestant: { id: 'ada', name: 'ada' },
                place_before: 3,
                place_after: 1,
                regrading: [],
                cells: [
                  {
                    column: 'points',
                    before: '1',
                    after: '7.5',
                    text_before: null,
                    text_after: null,
                    outcome_before: null,
                    outcome_after: null,
                    waiting: [],
                  },
                ],
              },
            ],
          },
        ],
      } satisfies Schemas['RunRegradeSummary']);
    }
    if (path.endsWith('/organise/queue')) {
      return json(route, [
        {
          closed_at: '2026-10-01T12:00:00Z',
          contestant: { id: 'ada', name: 'ada' },
          submissions: [
            {
              number: 4,
              counted_by: [{ leaderboard: 'gradebook', column: 'points' }],
              marks: [
                {
                  value: 'score',
                  mark: state.marked ? '7.5' : null,
                  at_least: '0',
                  at_most: '10',
                },
              ],
            },
          ],
        },
      ] satisfies Schemas['QueuedContestant'][]);
    }
    if (route.request().method() === 'GET') return json(route, []);
    return route.fulfill({ status: 404, body: route.request().url() });
  });
  await page.route('**/api/v1/time', (route) =>
    json(route, { now: '2026-10-25T00:00:00Z' } satisfies Schemas['ServerTime']),
  );
  await page.route('**/api/v1/me', (route) =>
    json(route, {
      user: {
        id: 7,
        username: 'kenny',
        name: 'Kenny Lewi',
        avatar_url: null,
        email: 'kenny@example.org',
      },
      roles: [
        { names: { org: 'acme', contest: 'spring', task: null }, role: 'manager' },
      ],
      orgs: ['acme'],
      contests: [{ org: 'acme', contest: 'spring', task: null }],
      tasks: [],
      workflow_owners: ['kenny'],
      degraded: false,
    } satisfies Schemas['Me']),
  );
  const file = (
    path: string,
    content: string,
    href: string | null = null,
  ): Schemas['FileContent'] => ({
    path,
    encoding: 'utf-8',
    content,
    token: 't',
    upload: null,
    version: 'v0',
    href,
  });
  await page.route(/\/files\/contest\.yaml$/, (route) =>
    json(
      route,
      file(
        'contest.yaml',
        'name: Spring\nstart: 2030-10-01T09:00:00Z\nend: 2030-10-01T14:00:00Z\n',
      ),
    ),
  );
  await page.route(/\/files\/task\.yaml$/, (route) =>
    json(
      route,
      file(
        'task.yaml',
        'name: Sum\nworkflow: unicon/classic@v6\n',
        '/-/downloads/acme/spring/sum/versions/v0/task.yaml',
      ),
    ),
  );
  await page.route(/\/tree(\?|$)/, (route) =>
    route.fulfill({
      status: 404,
      contentType: 'application/problem+json',
      body: JSON.stringify({
        code: 'not_found',
        status: 404,
        title: 'not found',
        detail: 'missing',
      }),
    }),
  );
  await page.route('**/api/v1/orgs/acme/contests/spring/tasks/sum', (route) => {
    if (!new URL(route.request().url()).pathname.endsWith('/tasks/sum'))
      return route.fallback();
    return json(route, {
      ...TASK,
      results: state.released
        ? {
            released: true,
            history: [
              {
                action: 'released',
                at: '2026-10-25T01:00:00Z',
                by: 7,
                by_name: 'kenny',
              },
            ],
          }
        : TASK.results,
    });
  });
  await page.route('**/tasks/sum/organise/queue', (route) =>
    json(route, [
      {
        closed_at: '2026-10-01T12:00:00Z',
        contestant: { id: 'ada', name: 'ada' },
        submissions: [
          {
            number: 4,
            counted_by: [{ leaderboard: 'gradebook', column: 'points' }],
            marks: [
              {
                value: 'score',
                mark: state.marked ? '7.5' : null,
                at_least: '0',
                at_most: '10',
              },
            ],
          },
        ],
      },
    ] satisfies Schemas['QueuedContestant'][]),
  );
  await page.route('**/entries?*', (route) => {
    state.marked = true;
    return json(route, {
      value: 'score',
      mark: '7.5',
      by: 7,
      at: '2026-10-25T01:00:00Z',
    } satisfies Schemas['EnteredMark']);
  });
  await page.route('**/api/v1/**/leaderboards', (route) =>
    json(route, [
      {
        key: 'gradebook',
        title: 'Gradebook',
        audience: { who: 'organisers', rows: 'all' },
        headers: [
          {
            name: 'points',
            decimals: null,
            at_least: '0',
            at_most: '10',
            self_reported: [],
          },
        ],
        sort: [{ column: 'points', way: 'desc' }],
        dropped: [],
        as_organiser: true,
        frozen_from: null,
        rows: [
          {
            place: 1,
            grading: null,
            frozen: 0,
            contestant: { id: 'ada', name: 'ada' },
            cells: [
              {
                column: 'points',
                number: state.marked ? '7.5' : null,
                text: null,
                outcome: null,
                hidden: !state.marked,
                counted: [{ task: 'sum', number: 4 }],
                waiting: null,
              },
            ],
          },
        ],
      },
    ] satisfies Schemas['Leaderboard'][]),
  );
  await page.route('**/results/release', (route) => {
    const body = route.request().postDataJSON() as { confirm?: boolean };
    if (!body.confirm) {
      return route.fulfill({
        status: 409,
        contentType: 'application/problem+json',
        body: JSON.stringify({
          code: 'confirmation_required',
          detail: 'Score becomes visible to contestants.',
          status: 409,
          title: 'confirmation required',
        }),
      });
    }
    state.released = true;
    return json(route, {
      released: true,
      history: [
        { action: 'released', at: '2026-10-25T01:00:00Z', by: 7, by_name: 'kenny' },
      ],
    } satisfies Schemas['Results']);
  });
  await page.route('**/freeze', (route) => {
    if (route.request().method() === 'GET') {
      return json(route, {
        from: '2030-10-01T13:00:00Z',
        until: 'organisers',
        active: state.frozen,
        ended_at: state.frozen ? null : '2026-10-25T01:00:00Z',
        ended_by: state.frozen ? null : 7,
        ended_by_name: state.frozen ? null : 'kenny',
      } satisfies Schemas['FreezeState']);
    }
    return route.fallback();
  });
  await page.route('**/freeze/end', (route) => {
    const body = route.request().postDataJSON() as { confirm?: boolean };
    if (!body.confirm) {
      return route.fulfill({
        status: 409,
        contentType: 'application/problem+json',
        body: JSON.stringify({
          code: 'confirmation_required',
          detail: 'Every row becomes visible, and this freeze cannot be put back.',
          status: 409,
          title: 'confirmation required',
        }),
      });
    }
    state.frozen = false;
    return json(route, {
      from: '2030-10-01T13:00:00Z',
      until: 'organisers',
      active: false,
      ended_at: '2026-10-25T01:00:00Z',
      ended_by: 7,
      ended_by_name: 'kenny',
    } satisfies Schemas['FreezeState']);
  });
}

test('a manager marks a submission, and reads the leaderboard and what a regrade moved', async ({
  page,
}) => {
  await stub(page);
  await page.goto('/orgs/acme/contests/spring/tasks/sum/marking');
  await page.getByRole('textbox', { name: 'score' }).fill('7.5');
  await page.getByRole('textbox', { name: 'score' }).press('Enter');
  await expect(page.getByText(/Saved /)).toBeVisible();

  await page.goto('/contests/acme/spring/leaderboards');
  await expect(page.getByRole('table', { name: 'Gradebook' })).toContainText('7.5');

  await page.goto('/orgs/acme/contests/spring/tasks/sum/regrades/r1');
  await expect(page.getByRole('table', { name: 'Gradebook' })).toContainText(
    'moved from 3 to 1',
  );
});
