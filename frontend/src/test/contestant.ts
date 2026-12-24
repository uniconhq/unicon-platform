import { http, HttpResponse } from 'msw';
import type {
  ContestHome,
  Contestant,
  InputField,
  MyEntry,
  OrganisedContestant,
  PublicContest,
  RunShown,
  Submission,
  TaskPage,
  TaskRelease,
  Upload,
} from '@/api/schema';
import type { GradingResult } from '@/api/types';

/**
 * The contestant's world for the tests: acme/spring running around the fake
 * server clock's 10:00, its one released task, and the registrations an
 * organiser decides. Each handler answers for any org and contest name, so a
 * test only overrides what it is about, at the addresses below.
 */
export const CONTEST_API = '/api/v1/orgs/:org/contests/:contest';
export const TASK_API = `${CONTEST_API}/tasks/:task`;
export const PUBLIC_API = '/api/v1/public/contests';

const OPEN: TaskRelease = { released: true, visible: true, open: true, closed: null };

const CONTESTANT_ID = '0e000000-0000-4000-8000-000000000007';

/**
 * The signed-in kenny's contestant: kenny alone, signed up, pending, until a
 * test says otherwise.
 */
export function contestant(overrides: Partial<Contestant> = {}): Contestant {
  return {
    id: CONTESTANT_ID,
    name: null,
    display_name: 'kenny',
    status: 'pending',
    registered_at: '2026-09-12T09:00:00Z',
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
        user_id: 7,
        user: { id: 7, username: 'kenny', name: 'Kenny Lewi', avatar_url: null },
        way_kind: 'signup',
        way_name: null,
        joined_at: '2026-09-12T09:00:00Z',
      },
    ],
    ...overrides,
  };
}

/**
 * The caller's part in a contest where everyone enters alone and anyone may
 * sign up: in no contestant, free to register, until a test says otherwise.
 */
export function entry(overrides: Partial<MyEntry> = {}): MyEntry {
  return {
    contestant: null,
    invitations: [],
    registration_open: true,
    can_register: true,
    asks_code: false,
    refused: null,
    most: 1,
    fewest: 1,
    locks: 'start',
    may: { rename: null, invite: null, leave: null, move: null },
    leaving_deletes: false,
    ...overrides,
  };
}

/** The caller registered, their contestant as `overrides` says. */
export function registration(overrides: Partial<Contestant> = {}): MyEntry {
  return entry({ contestant: contestant(overrides), can_register: false });
}

export function home(overrides: Partial<ContestHome> = {}): ContestHome {
  return {
    where: { org: 'acme', contest: 'spring' },
    name: 'Spring 2026',
    description: 'Four tasks, five hours.',
    start: '2026-09-12T09:00:00Z',
    end: '2026-09-12T10:30:00Z',
    state: 'published',
    registration: entry(),
    organises: false,
    now: '2026-09-12T10:00:00Z',
    standing: [],
    tasks: [
      {
        name: 'sum',
        label: 'A',
        title: 'Sum of Two',
        release: OPEN,
        due: null,
        closes: '2026-09-12T10:30:00Z',
      },
    ],
    ...overrides,
  };
}

/**
 * A contestant input, a file input for the solution unless told otherwise, as
 * the task's page serves it.
 */
export function inputField(overrides: Partial<InputField> = {}): InputField {
  return {
    id: 'submission',
    type: 'file',
    label: 'Your solution',
    options: null,
    default: null,
    min: null,
    max: null,
    max_size: 10 * 1024 * 1024,
    parts: null,
    ...overrides,
  };
}

/** The language of the solution, as an enum input with Python alone. */
export const languageField = inputField({
  id: 'language',
  type: 'enum',
  label: 'language',
  options: [{ id: 'python', name: 'Python' }],
});

export const taskPage: TaskPage = {
  name: 'sum',
  label: 'A',
  title: 'Sum of Two',
  statement: '# Sum\n\nRead two numbers and print their **sum**.\n',
  submissions: { max: 50, rate: { count: 1, per: 30 } },
  inputs: [inputField(), languageField],
  release: OPEN,
  due: null,
  closes: '2026-09-12T10:30:00Z',
  marks: null,
  runs: [],
  shown_inputs: {},
};

export const publicContest: PublicContest = {
  where: { org: 'acme', contest: 'spring' },
  name: 'Spring 2026',
  description: 'Four tasks, five hours.',
  start: '2026-09-12T09:00:00Z',
  end: '2026-09-12T10:30:00Z',
  tasks: [{ name: 'sum', label: 'A', title: 'Sum of Two' }],
};

/** A contestant as organisers read it: carol alone, signed up, pending, until a test
 * says otherwise. */
export function organisedContestant(
  overrides: Partial<OrganisedContestant> = {},
): OrganisedContestant {
  return {
    ...contestant(),
    id: '0e000000-0000-4000-8000-000000000020',
    display_name: 'carol',
    members: [
      {
        user_id: 20,
        user: {
          id: 20,
          username: 'carol',
          name: 'Carol',
          email: 'carol@example.org',
          avatar_url: null,
        },
        way_kind: 'signup',
        way_name: null,
        joined_at: '2026-09-12T09:00:00Z',
      },
    ],
    ...overrides,
  };
}

/** The home answering each record in turn, then the last one for good. */
export function homesInTurn(records: ContestHome[]) {
  let asked = 0;
  return http.get(`${CONTEST_API}/home`, () => {
    const record = records[Math.min(asked, records.length - 1)];
    asked += 1;
    return HttpResponse.json(record);
  });
}

// Submitting

export const DOOR_URL = '/-/uploads/';

/** A contestant who has not submitted to the task yet. */
export const noSubmissions = http.get(`${TASK_API}/submissions`, () =>
  HttpResponse.json([]),
);

/** A submission's grading as the contestant sees it: queued, nothing shown yet.
 * */
export function grading(overrides: Partial<GradingResult> = {}): GradingResult {
  return {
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
    ...overrides,
  };
}

/** A graded run of the samples, with what it reported. */
function sampleRun(place: number, reports: RunShown['reports']): RunShown {
  return {
    group: 'samples',
    place,
    id: null,
    dropped: false,
    key: {},
    state: null,
    reports,
    outcomes: [],
    texts: {},
  };
}

/**
 * A graded one, with the compile log written once and the two runs of the
 * samples, each with what it reported.
 */
export const gradedSamples = grading({
  status: 'graded',
  once: { reports: {}, outcomes: {}, texts: { log: { name: null, output: null } } },
  runs: [
    sampleRun(1, [
      { title: 'Run time', unit: 'ms', number: '12' },
      { title: 'Memory used', unit: 'KB', number: '2048' },
    ]),
    sampleRun(2, []),
  ],
});

export function submission(
  number: number,
  graded: GradingResult | null,
  overrides: Partial<Submission> = {},
): Submission {
  return {
    number,
    submitted_at: `2026-09-12T09:${String(number).padStart(2, '0')}:00Z`,
    grading: graded,
    ...overrides,
  };
}

/**
 * The upload routes and the object store, answering every slot with a form
 * posted to the store and every completion as verified, and keeping each
 * request so a test can check what went where.
 */
export function uploadStore() {
  const seen = {
    slots: [] as unknown[],
    sent: [] as { id: string; bytes: number }[],
    completed: [] as string[],
    submits: [] as unknown[],
  };
  let made = 0;
  const handlers = [
    http.post(`${TASK_API}/uploads`, async ({ request }) => {
      const body = (await request.json()) as {
        input: string;
        filename: string;
        size: number;
      };
      seen.slots.push(body);
      made += 1;
      const id = `00000000-0000-4000-8000-00000000000${made}`;
      return HttpResponse.json(
        {
          id,
          url: `${DOOR_URL}${id}`,
          ready: false,
          expires_at: '2026-09-12T10:15:00Z',
        },
        { status: 201 },
      );
    }),
    http.put(`${DOOR_URL}:upload`, async ({ request, params }) => {
      const body = await request.arrayBuffer();
      seen.sent.push({ id: String(params['upload']), bytes: body.byteLength });
      return new HttpResponse(null, { status: 200 });
    }),
    http.post(`${TASK_API}/uploads/:upload/complete`, ({ params }) => {
      const id = String(params['upload']);
      seen.completed.push(id);
      const upload: Upload = {
        id,
        input: 'submission',
        filename: 'main.py',
        content_type: null,
        size: 1,
        sha256: 'a'.repeat(64),
        status: 'verified',
      };
      return HttpResponse.json(upload);
    }),
  ];
  return { seen, handlers };
}
