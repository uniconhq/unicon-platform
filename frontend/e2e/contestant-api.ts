import type { Page } from '@playwright/test';
import type { components } from '../src/api/schema';
import { json } from './answers';

type Schemas = components['schemas'];

const CONTEST = {
  where: { org: 'acme', contest: 'spring' },
  name: 'Spring 2026',
  description: 'Four tasks, five hours.',
  start: '2026-09-29T09:00:00Z',
  end: '2026-09-29T12:00:00Z',
};
const OPEN = { released: true, visible: true, open: true, closed: null };
const CONTESTANT = '0e000000-0000-4000-8000-000000000007';

/** The caller's own row, which the home and the leaderboards show and the task list's points follow. */
function homeStanding(): Schemas['Leaderboard'] {
  return {
    key: 'gradebook',
    title: 'Gradebook',
    audience: { who: 'contestants', rows: 'own' },
    headers: [
      {
        name: 'points',
        decimals: null,
        // The server leaves the bounds out for anyone but organisers.
        at_least: null,
        at_most: null,
        self_reported: [],
      },
    ],
    sort: [{ column: 'points', way: 'desc' }],
    dropped: [],
    as_organiser: false,
    frozen_from: null,
    rows: [
      {
        place: null,
        grading: null,
        frozen: 0,
        contestant: { id: CONTESTANT, name: 'carol' },
        cells: [
          {
            column: 'points',
            number: '62',
            text: null,
            outcome: null,
            hidden: false,
            counted: [{ task: 'sum', number: 1 }],
            waiting: null,
          },
        ],
      },
    ],
  };
}

/** What a contestant's page reads. The stub keeps just enough state for each answer to
 * follow from the last. */
export async function stubContestantApi(page: Page, signedIn: boolean) {
  const state = {
    registered: false,
    homeReads: 0,
    announcements: [] as Schemas['Announcement'][],
  };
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
    signedIn
      ? json(route, {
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
        } satisfies Schemas['Me'])
      : json(
          route,
          { code: 'unauthenticated', status: 401, title: 'x', detail: 'x' },
          401,
        ),
  );
  await page.route('**/api/v1/public/contests', (route) =>
    json(route, [{ ...CONTEST, tasks: [] }] satisfies Schemas['PublicContest'][]),
  );
  await page.route('**/api/v1/public/contests/acme/spring', (route) =>
    json(route, {
      ...CONTEST,
      tasks: [{ name: 'sum', label: 'A', title: 'Sum of Two' }],
    } satisfies Schemas['PublicContest']),
  );
  await page.route('**/api/v1/public/contests/acme/spring/tasks/sum', (route) =>
    json(route, {
      task: { name: 'sum', label: 'A', title: 'Sum of Two' },
      statement: '# Sum\n\nPrint the sum of two numbers.\n',
      runs: [],
      shown_inputs: {},
    } satisfies Schemas['PublicStatement']),
  );
  await page.route('**/api/v1/contests', (route) =>
    json(route, [
      {
        ...CONTEST,
        visibility: 'everyone',
        status: state.registered ? 'pending' : null,
      },
    ] satisfies Schemas['ContestSummary'][]),
  );

  /** The caller's contestant, carol alone, as the backend answers it. */
  const contestantOf = (status: 'pending' | 'approved'): Schemas['Contestant'] => ({
    id: CONTESTANT,
    name: null,
    display_name: 'carol',
    status,
    registered_at: '2026-09-29T10:00:00Z',
    decided_at: null,
    reason: null,
    invites: [],
    time_extension: 0,
    extension_tasks: null,
    submitted: false,
    complete: true,
    locked: false,
    members: [
      {
        user_id: 20,
        user: { id: 20, username: 'carol', name: 'Carol', avatar_url: null },
        way_kind: 'signup',
        way_name: null,
        joined_at: '2026-09-29T10:00:00Z',
      },
    ],
  });

  /** The caller's entry: free to register, then registered alone, pending, then approved. */
  const registration = () => {
    const entry: Schemas['MyEntry'] = {
      contestant: null,
      invitations: [],
      registration_open: true,
      can_register: true,
      asks_code: false,
      refused: null,
      most: 1,
      fewest: 1,
      locks: 'start',
      may: {
        rename: 'Everyone enters this contest alone, so there is no team name to give.',
        invite:
          'Everyone enters this contest alone, so there is no team to invite anyone into.',
        leave: 'You have not entered this contest.',
        move: null,
      },
      leaving_deletes: false,
    };
    if (!state.registered) return entry;
    state.homeReads += 1;
    const contestant = contestantOf(state.homeReads < 2 ? 'pending' : 'approved');
    return {
      ...entry,
      contestant,
      can_register: false,
      may: { ...entry.may, leave: null },
      leaving_deletes: true,
    };
  };

  await page.route('**/api/v1/orgs/acme/contests/spring/**', (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith('/contestants') && request.method() === 'POST') {
      state.registered = true;
      return json(route, contestantOf('pending'), 201);
    }
    if (path.endsWith('/home')) {
      const entry = registration();
      const approved = entry.contestant?.status === 'approved';
      return json(route, {
        ...CONTEST,
        state: 'published',
        registration: entry,
        organises: false,
        now: '2026-09-29T10:00:00Z',
        standing: approved ? [homeStanding()] : [],
        tasks: [
          {
            name: 'sum',
            label: 'A',
            title: 'Sum of Two',
            release: OPEN,
            due: null,
            closes: CONTEST.end,
          },
        ],
      } satisfies Schemas['ContestHome']);
    }
    if (path.endsWith('/tasks/sum/page')) {
      return json(route, {
        name: 'sum',
        label: 'A',
        title: 'Sum of Two',
        statement: '# Sum\n\nPrint the sum of two numbers.\n',
        submissions: { max: 50, rate: { count: 1, per: 30 } },
        inputs: [
          {
            id: 'submission',
            type: 'file',
            label: 'Your solution',
            options: null,
            default: null,
            min: null,
            max: null,
            max_size: 10485760,
            parts: null,
          },
          {
            id: 'language',
            type: 'enum',
            label: 'language',
            options: [{ id: 'python', name: 'Python' }],
            default: null,
            min: null,
            max: null,
            max_size: 10485760,
            parts: null,
          },
        ],
        release: OPEN,
        due: null,
        closes: CONTEST.end,
        marks: null,
        runs: [],
        shown_inputs: {},
      } satisfies Schemas['TaskPage']);
    }
    if (path.endsWith('/tasks/sum/submissions')) return json(route, []);
    if (path.endsWith('/leaderboards')) return json(route, [homeStanding()]);
    if (path.endsWith('/questions') && request.method() === 'GET') {
      return json(route, []);
    }
    if (path.endsWith('/announcements')) return json(route, state.announcements);
    return route.fulfill({ status: 404, body: 'not stubbed' });
  });
  return state;
}
