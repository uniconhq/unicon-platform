import { expect, test, type Page } from '@playwright/test';
import type { components } from '../src/api/schema';
import { invite } from '../src/test/invites';
import { cell, header, leaderboard, row } from '../src/test/leaderboard';
import { ABILITIES } from '../src/test/may';
import { CLASSIC, PRIMITIVES, workflowItem } from '../src/test/workflows';
import { json } from './answers';
import { stubContestantApi } from './contestant-api';
import { organiserState, stubOrganiserApi } from './organiser-api';
import { workflowDraftOf } from './settings';

type Schemas = components['schemas'];

/**
 * Every page at a phone's width, in both colours, with names as long as
 * people's are: the page never scrolls sideways, and whatever can be pressed
 * can be scrolled to and is not covered. The API is stubbed.
 */
test.use({ viewport: { width: 390, height: 844 } });

const SPRING = '/api/v1/orgs/acme/contests/spring';
const SUM = `${SPRING}/tasks/sum`;
const AT = '2026-09-29T09:30:00Z';
const LONG = 'wei-ling-tan-mei-xuan-2026';
const EMAIL = 'muhammad.faiz.abdullah@students.example-university.edu.sg';
const TITLE = 'National Olympiad in Informatics, Selection Round 2026';

const PERSON: Schemas['Person'] = {
  id: 21,
  username: LONG,
  name: 'Tan Wei Ling, Mei Xuan',
  avatar_url: null,
};

const BOARD = leaderboard({
  title: 'Final standings after the appeals',
  headers: ['points', 'solved', 'penalty', 'last_solved_at', 'best_run_time'].map(
    (name) => header(name),
  ),
  sort: [{ column: 'points', way: 'desc' }],
  rows: [1, 2, 3].map((place) =>
    row(`${LONG}-${String(place)}`, {
      place,
      cells: ['points', 'solved', 'penalty', 'last_solved_at', 'best_run_time'].map(
        (name) => cell(name, { number: '1234.5678' }),
      ),
    }),
  ),
});

const QUESTION: Schemas['Question'] = {
  answered: false,
  asked_at: AT,
  asker: LONG,
  body: 'May the two numbers be negative, and may they be larger than 2147483647?',
  closed: false,
  contest: { org: 'acme', contest: 'spring', task: null },
  may_answer: true,
  messages: [],
  number: 1,
  task: 'sum',
  title: 'The limits of the two numbers in the second group of tests',
};

const ANNOUNCEMENT: Schemas['Announcement'] = {
  where: { org: 'acme', contest: 'spring', task: null },
  number: 1,
  title: 'The rooms of the afternoon session have moved',
  body: 'We meet in B1. See https://example.org/a/very/long/address/of/a/room/that/moved',
  posted_at: AT,
  closed: false,
  answers_question: false,
  answers: null,
};

/** What each page reads besides the shared stubs, by its address. */
async function answers(page: Page, bodies: Record<string, unknown>) {
  for (const [path, body] of Object.entries(bodies))
    await page.route(
      (url) => url.pathname === path,
      (route) =>
        route.request().method() === 'GET' ? json(route, body) : route.fallback(),
    );
}

async function stubContestant(page: Page) {
  const state = await stubContestantApi(page, true);
  state.registered = true;
  state.homeReads = 2;
  state.announcements = [ANNOUNCEMENT];
  await answers(page, {
    '/api/v1/workflows': [],
    '/api/v1/me/invites': [
      invite({
        where: { org: 'acme', contest: 'spring', task: null },
        contest_title: TITLE,
      }),
    ],
    '/api/v1/me/sessions': [
      {
        id: 'here',
        current: true,
        user_agent: 'Mozilla/5.0 (iPhone) Safari/605.1',
        created_at: AT,
        last_seen_at: AT,
      },
    ] satisfies Schemas['SessionInfo'][],
    [`${SPRING}/leaderboards`]: [BOARD],
    [`${SPRING}/questions`]: [QUESTION],
    [`${SPRING}/home/announcements`]: [ANNOUNCEMENT],
    [`${SUM}/page/announcements`]: [ANNOUNCEMENT],
  });
}

async function stubOrganiser(page: Page) {
  const state = organiserState();
  state.orgMade = true;
  state.failed = 2;
  state.contestYaml = state.contestYaml.replace('Spring 2026', TITLE);
  state.contestYaml +=
    'registration:\n  ways:\n    - invite: {}\n    - signup: {name: Students, code: spring}\nleaderboards:\n  final:\n    title: Final standings after the appeals\n    columns: {points: sum.score, best: sum.score}\n    sort: [{column: points}]\nfreeze: {from: 2030-10-01T13:00:00Z, until: organisers}\n';
  await stubOrganiserApi(page, state);
  const contestant = (status: Schemas['Status'], at: number) => ({
    id: `0e000000-0000-4000-8000-00000000000${String(at)}`,
    name: null,
    display_name: LONG,
    status,
    registered_at: AT,
    decided_at: null,
    reason: status === 'rejected' ? 'Only students of the university enter' : null,
    invites: [],
    time_extension: 1800,
    extension_tasks: null,
    submitted: true,
    complete: true,
    locked: false,
    members: [
      {
        user_id: 21,
        user: { ...PERSON, email: EMAIL },
        way_kind: 'signup',
        way_name: 'Students',
        joined_at: AT,
      },
    ],
  });
  const graded = (number: number): Schemas['FeedEntry'] => ({
    task: 'sum',
    label: 'A',
    may_manage: true,
    by: { contestant: 'e', contestant_name: null, user_id: 21, username: LONG },
    may: { retry: null, score_again: null, cancel: null },
    grading: {
      id: `9d2f0c1e-0000-4000-8000-00000000000${String(number)}`,
      attempt: 2,
      automatic: false,
      cancel_reason: null,
      change: null,
      dispatched_at: AT,
      error: 'The machine went away.',
      finished_at: AT,
      last_good: null,
      latest: true,
      limit: null,
      publication: 1,
      queued_at: AT,
      regrade: null,
      retry_limit: null,
      scored: true,
      started_at: AT,
      status: 'system_error',
      submission_number: number,
      submitted_at: AT,
      submitted_by: 21,
    },
  });
  const holders: Schemas['Holder'][] = [
    {
      at_names: { org: 'acme', contest: 'spring', task: null },
      may_change: true,
      role: 'manager',
      user: PERSON,
    },
  ];
  const invites = [
    invite({
      where: { org: 'acme', contest: 'spring', task: null },
      username: null,
      email: EMAIL,
    }),
  ];
  const publications: Schemas['Publication'][] = [1, 2].map((number) => ({
    number,
    version: `v${String(number)}`,
    grading_changed: true,
    changes: ['The time limit changes.'],
    at: AT,
    check: null,
    failed_checks: [],
    failed_programs: [],
  }));
  const queued: Schemas['QueuedContestant'][] = [
    {
      closed_at: AT,
      contestant: { id: 'e', name: LONG },
      submissions: [
        {
          number: 4,
          counted_by: [{ leaderboard: 'final', column: 'points' }],
          marks: [{ value: 'score', mark: null, at_least: '0', at_most: '10' }],
        },
      ],
    },
  ];
  const summary: Schemas['RunRegradeSummary'] = {
    id: 'r1',
    cause: 'save',
    publication: 2,
    total: 12,
    running: 0,
    failed: 0,
    unread: 0,
    more_changed: 0,
    changed: [],
    leaderboards: [
      {
        leaderboard: 'final',
        title: BOARD.title,
        unread: false,
        headers: [],
        sort: [],
        rows: [
          {
            contestant: { id: 'e', name: LONG },
            place_before: 3,
            place_after: 1,
            regrading: [],
            cells: ['points', 'penalty'].map((column) => ({
              column,
              before: '1234.5678',
              after: '7.5',
              text_before: null,
              text_after: null,
              outcome_before: null,
              outcome_after: null,
              waiting: [],
            })),
          },
        ],
      },
    ],
  };
  const machines: Schemas['OrgMachine'][] = [
    {
      id: 1,
      name: 'Lab PC 3, by the window (RTX 4090)',
      online: true,
      kind: 'strict',
      spec: {
        memory_mb: 7812,
        cores: 4,
        disk_gb: 38,
        gpus: 1,
        gpu_memory_mb: 24576,
        cuda: 12.4,
      },
      problem: null,
      update: 'docker pull registry.example.org/unicon/machine && docker rm unicon',
    },
  ];
  await answers(page, {
    '/api/v1/contests': [],
    '/api/v1/me/invites': [],
    '/api/v1/roles/abilities': ABILITIES,
    '/api/v1/primitives': PRIMITIVES,
    '/api/v1/workflows/kenny/tuned': workflowItem({ versions: ['v1'] }),
    '/api/v1/workflows/kenny/tuned/draft': workflowDraftOf(CLASSIC, 'token'),
    '/api/v1/workflows/kenny/tuned/tree': [],
    [`${SPRING}/organise/contestants`]: [
      contestant('pending', 1),
      contestant('approved', 2),
      contestant('rejected', 3),
    ],
    [`${SPRING}/gradings`]: [graded(1), graded(2)],
    [`${SUM}/gradings`]: [graded(1), graded(2)],
    [`${SPRING}/announcements`]: [ANNOUNCEMENT],
    [`${SUM}/announcements`]: [ANNOUNCEMENT],
    [`${SPRING}/organise/questions`]: [QUESTION],
    '/api/v1/orgs/acme/questions': [QUESTION],
    [`${SUM}/publications`]: publications,
    [`${SUM}/organise/queue`]: queued,
    [`${SUM}/regrades/r1`]: summary,
    '/api/v1/orgs/acme/machines': machines,
    ...Object.fromEntries<unknown>(
      ['/api/v1/orgs/acme', SPRING, SUM].flatMap((at) => [
        [`${at}/roles`, holders],
        [`${at}/invites`, invites],
      ]),
    ),
    [`${SPRING}/freeze`]: {
      from: AT,
      until: 'organisers',
      active: true,
      ended_at: null,
      ended_by: null,
      ended_by_name: null,
    } satisfies Schemas['FreezeState'],
  });
}

const CONTEST = '/orgs/acme/contests/spring';
const TASK = `${CONTEST}/tasks/sum`;

const PAGES: Record<string, { stub: (page: Page) => Promise<unknown>; at: string[] }> =
  {
    'a visitor': {
      stub: (page) => stubContestantApi(page, false),
      at: [
        '/',
        '/login',
        '/contests/acme/spring',
        '/contests/acme/spring/tasks/sum',
        '/no-such-page',
      ],
    },
    'a contestant': {
      stub: stubContestant,
      at: [
        '/',
        '/account',
        '/invites',
        '/contests/acme/spring',
        '/contests/acme/spring/tasks/sum',
        '/contests/acme/spring/leaderboards',
        '/contests/acme/spring/questions',
      ],
    },
    'an organiser of an org': {
      stub: stubOrganiser,
      at: [
        '/',
        '/orgs',
        '/orgs/new',
        '/orgs/acme',
        '/orgs/acme/organisers',
        '/orgs/acme/questions',
        '/orgs/acme/settings',
        '/orgs/acme/machines',
        '/workflows',
        '/workflows/kenny/tuned',
      ],
    },
    'an organiser of a contest': {
      stub: stubOrganiser,
      at: [
        CONTEST,
        ...[
          'settings',
          'entry',
          'contestants',
          'gradings',
          'leaderboards',
          'announcements',
          'questions',
          'organisers',
        ].map((section) => `${CONTEST}/${section}`),
      ],
    },
    'an organiser of a task': {
      stub: stubOrganiser,
      at: [
        TASK,
        ...[
          'gradings',
          'marking',
          'publications',
          'announcements',
          'organisers',
          'settings',
          'regrades/r1',
        ].map((section) => `${TASK}/${section}`),
      ],
    },
  };

/**
 * What a phone cannot reach of what `root` holds: each thing to press is
 * scrolled to, and its middle must then be on the screen with nothing over
 * it. The breadcrumb has tests of its own below. A string the browser runs,
 * since these tests are typed without the DOM's types.
 */
const outOfReach = (root: string) => `(() => {
  const found = [];
  const wide = document.documentElement.scrollWidth;
  if (wide > innerWidth) found.push('the page is ' + wide + ' wide');
  const press = 'a[href], button, input, select, textarea, summary, [role="button"]';
  for (const one of document.querySelector('${root}').querySelectorAll(press)) {
    if (one.disabled || one.textContent === 'Skip to content') continue;
    if (one.closest('nav[aria-label="Breadcrumb"]') !== null) continue;
    const seen = one.labels?.[0]?.contains(one) ? one.labels[0] : one;
    if (!seen.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
    seen.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
    const box = [...seen.getClientRects()][0];
    if (box === undefined || box.width < 2) continue;
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    if (seen.contains(document.elementFromPoint(x, y))) continue;
    const name = one.getAttribute('aria-label') ?? one.textContent.trim().slice(0, 60);
    found.push(one.tagName + ' ' + name + ' at ' + Math.round(x) + ',' + Math.round(y));
  }
  return found;
})()`;

for (const [who, { stub, at }] of Object.entries(PAGES))
  for (const colorScheme of ['light', 'dark'] as const)
    test(`${who} reaches everything on a phone, in ${colorScheme}`, async ({
      context,
    }) => {
      test.slow();
      for (const address of at) {
        // A tab for each: WebKit's crashes now and then when it loads page after page.
        const page = await context.newPage();
        await page.emulateMedia({ colorScheme });
        await stub(page);
        await page.goto(address);
        await expect(page.getByRole('main')).toBeVisible();
        await page.waitForLoadState('networkidle');
        expect(await page.evaluate(outOfReach('body')), address).toEqual([]);
        await page.close();
      }
    });

test('a dialog fits a phone, and everything in it is reached', async ({ page }) => {
  await stubOrganiser(page);
  for (const [address, button] of [
    [CONTEST, /^Change A · /],
    [`${CONTEST}/contestants`, /^Change the extra time of /],
    [`${CONTEST}/gradings`, /^Retry /],
    [`${CONTEST}/organisers`, /^Remove /],
  ] as const) {
    await page.goto(address);
    await page.getByRole('button', { name: button }).first().click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toHaveCSS('opacity', '1');
    await expect(dialog).toBeInViewport({ ratio: 1 });
    expect(await page.evaluate(outOfReach('[role="dialog"]')), address).toEqual([]);
  }
});

test('a task’s breadcrumb menu can be tapped on a phone', async ({ page }) => {
  await stubOrganiser(page);
  await page.goto(`${TASK}/gradings`);
  const arrow = page.getByRole('button', { name: 'sum menu' });
  await expect(arrow).toBeVisible();
  const box = await arrow.boundingBox();
  expect(box?.width).toBeGreaterThanOrEqual(18);
  await arrow.click();
  await expect(page.getByRole('menuitem', { name: 'Marking' })).toBeVisible();
});

test('Sign in is read whole on a phone', async ({ page }) => {
  await stubContestantApi(page, false);
  await page.goto('/contests/acme/spring/tasks/sum');
  await expect(page.getByRole('heading', { name: 'A. Sum of Two' })).toBeVisible();
  const label = page.getByRole('banner').getByText('Sign in', { exact: true });
  await expect(label).toBeVisible();
  expect(
    await label.evaluate(
      (el: { scrollWidth: number; clientWidth: number }) =>
        el.scrollWidth - el.clientWidth,
    ),
  ).toBe(0);
});
