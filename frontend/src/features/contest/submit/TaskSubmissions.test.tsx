import { describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse, type RequestHandler } from 'msw';
import type { GradingResult, Submission, TaskPage } from '@/api/types';
import { formatExact } from '@/lib/exact';
import { renderApp } from '@/test/render';
import { problem, server, signedIn } from '@/test/server';
import { fakeTimerUser, passTime, withFakeTimers } from '@/test/timers';
import {
  gradedSamples,
  grading,
  inputField,
  languageField,
  submission,
  TASK_API,
  taskPage,
  DOOR_URL,
  uploadStore,
  CONTEST_API,
  entry,
  home,
  registration,
} from '@/test/contestant';

/** A file a submission was made with, at the address the backend gives it. */
const sent = (path: string) => ({
  path,
  href: `/-/downloads/acme/spring/sum/1/${path.split('/').map(encodeURIComponent).join('/')}`,
});

const PAGE = '/contests/acme/spring/tasks/sum';

/**
 * The server's clock agreeing with the browser's, so a submission made
 * `Date.now()`-relative reads as just made whichever answer comes in first.
 */
const agreeingClock = http.get('/api/v1/time', () =>
  HttpResponse.json({ now: new Date().toISOString() }),
);

function listing(submissions: Submission[]) {
  return http.get(`${TASK_API}/submissions`, () => HttpResponse.json(submissions));
}

/**
 * The submissions route taking every submit and listing what it took. A key
 * sent again answers with the submission it made, as the server does.
 */
function submissions(start: Submission[] = []) {
  const made: Submission[] = [...start];
  const bodies: { idempotency_key: string; inputs: Record<string, unknown> }[] = [];
  const byKey = new Map<string, Submission>();
  const handlers = [
    http.get(`${TASK_API}/submissions`, () => HttpResponse.json([...made].reverse())),
    http.post(`${TASK_API}/submissions`, async ({ request }) => {
      const body = (await request.json()) as (typeof bodies)[number];
      bodies.push(body);
      const earlier = byKey.get(body.idempotency_key);
      if (earlier !== undefined) return HttpResponse.json(earlier, { status: 201 });
      const created = submission(made.length + 1, grading());
      made.push(created);
      byKey.set(body.idempotency_key, created);
      return HttpResponse.json(created, { status: 201 });
    }),
  ];
  return { made, bodies, handlers };
}

/**
 * The task page at `at` for someone signed in, the task read with `page` over
 * the usual one. With `graded`, it lists submission 1 graded so, and opens it.
 */
function open(
  {
    page = {},
    graded,
    at = PAGE,
  }: { page?: Partial<TaskPage>; graded?: GradingResult; at?: string },
  ...handlers: RequestHandler[]
) {
  server.use(
    signedIn,
    http.get(`${TASK_API}/page`, () => HttpResponse.json({ ...taskPage, ...page })),
    ...(graded === undefined
      ? []
      : [
          listing([submission(1, graded)]),
          http.get(`${TASK_API}/submissions/:number`, () =>
            HttpResponse.json(submission(1, graded)),
          ),
        ]),
    ...handlers,
  );
  return renderApp(at);
}

const python = () => new File(['print(1)\n'], 'main.py', { type: 'text/x-python' });

/** A file as a folder picker gives it: with its path inside the folder chosen. */
function inFolder(path: string, content: string): File {
  const found = new File([content], path.slice(path.lastIndexOf('/') + 1));
  Object.defineProperty(found, 'webkitRelativePath', { value: path });
  return found;
}

/** What the panel should have worked the file above's digest out to. */
const PYTHON_SHA256 =
  'cc42155088fca5730758db72b2a5bca33112a941dfaa2d43098ec422ce4ea213';

describe('the submit panel', () => {
  it('gives each part of an input given per row a field of the input’s own kind', async () => {
    open(
      {
        page: {
          inputs: [
            inputField({
              id: 'tree',
              type: 'folder',
              label: 'Your tree',
              parts: [
                { title: 'Small grid', max_size: 1024 },
                { title: null, max_size: 1024 },
              ],
            }),
            inputField({
              id: 'seed',
              type: 'number',
              label: 'Seed',
              parts: [
                { title: null, max_size: 1024 },
                { title: null, max_size: 1024 },
              ],
            }),
          ],
        },
      },
      listing([]),
    );

    const form = await screen.findByRole('form', { name: 'Submit' });
    expect(within(form).getByLabelText('Small grid: a folder')).toHaveProperty(
      'webkitdirectory',
      true,
    );
    expect(within(form).getByLabelText('Part 2: a folder')).toHaveProperty(
      'webkitdirectory',
      true,
    );
    expect(within(form).getAllByRole('textbox', { name: /^Part [12]$/ })).toHaveLength(
      2,
    );
    // Each input given in parts is a group named by its label, its parts under it.
    const seed = within(form).getByRole('group', { name: 'Seed' });
    expect(within(seed).getAllByRole('textbox', { name: /^Part [12]$/ })).toHaveLength(
      2,
    );
  });

  it('shows a drop zone per file input, a choice for an enum and a field for each value', async () => {
    open(
      {
        page: {
          inputs: [
            inputField(),
            inputField({
              id: 'program',
              type: 'folder',
              label: 'Your program',
              max_size: 5 * 1024 * 1024,
            }),
            inputField({
              id: 'answers',
              type: 'file',
              label: 'Your answers',
              max_size: 1024 * 1024,
            }),
            inputField({
              id: 'language',
              type: 'enum',
              label: 'language',
              options: [{ id: 'python', name: 'Python' }],
            }),
            inputField({
              id: 'level',
              type: 'enum',
              label: 'Level',
              options: [
                { id: 'easy', name: 'easy' },
                { id: 'hard', name: 'hard' },
              ],
            }),
            inputField({ id: 'notes', type: 'text', label: 'Notes' }),
            inputField({
              id: 'alpha',
              type: 'number',
              label: 'Alpha',
              min: '0',
              max: '1',
              default: '0.5',
            }),
            inputField({ id: 'fast', type: 'boolean', label: 'Fast' }),
          ],
        },
      },
      listing([]),
    );

    const form = await screen.findByRole('form', { name: 'Submit' });
    const solution = within(form).getByLabelText('Your solution');
    const program = within(form).getByLabelText('Your program');
    expect(form.querySelectorAll('input[type="file"]')).toHaveLength(4);
    expect(solution).not.toHaveAttribute('multiple');
    expect(
      within(form).getByText(/Drop a file here or choose one\. At most 10 MB\./),
    ).toBeVisible();
    expect(program).toHaveAttribute('multiple');
    expect(within(form).getByLabelText('Your program: a folder')).toHaveProperty(
      'webkitdirectory',
      true,
    );
    expect(within(form).getByText(/At most 5 MB in all\./)).toBeVisible();
    expect(within(form).getByLabelText('Your answers')).not.toHaveAttribute('multiple');
    expect(within(form).getByText(/At most 1 MB\./)).toBeVisible();
    expect(within(form).getByText('language: Python')).toBeVisible();
    expect(within(form).queryByRole('combobox', { name: 'language' })).toBeNull();
    expect(within(form).getByRole('combobox', { name: 'Level' })).toHaveValue('');
    expect(within(form).getByRole('textbox', { name: 'Notes' })).toBeVisible();
    expect(within(form).getByRole('textbox', { name: 'Alpha' })).toHaveValue('0.5');
    expect(within(form).getByRole('checkbox', { name: 'Fast' })).not.toBeChecked();
  });

  it('sends each file to its slot, completes it and makes one submission', async () => {
    const store = uploadStore();
    const made = submissions();
    const user = userEvent.setup();
    open({}, ...store.handlers, ...made.handlers);

    await user.upload(await screen.findByLabelText('Your solution'), python());
    await user.click(screen.getByRole('button', { name: 'Submit' }));

    expect(await screen.findByText('Submitted as #1.')).toBeVisible();
    expect(store.seen.slots).toEqual([
      {
        input: 'submission',
        filename: 'main.py',
        size: 9,
        // The browser works the digest out itself, and the forge checks the
        // bytes against it as they arrive.
        sha256: PYTHON_SHA256,
        content_type: 'text/x-python',
      },
    ]);
    expect(store.seen.sent).toEqual([
      { id: '00000000-0000-4000-8000-000000000001', bytes: 9 },
    ]);
    expect(store.seen.completed).toEqual(['00000000-0000-4000-8000-000000000001']);
    expect(made.bodies).toHaveLength(1);
    expect(made.bodies[0]?.idempotency_key).toMatch(/^[A-Za-z0-9_-]{8,128}$/);
    expect(made.bodies[0]?.inputs).toEqual({
      submission: { uploads: ['00000000-0000-4000-8000-000000000001'] },
      language: { uploads: [], value: 'python' },
    });

    const list = await screen.findByRole('table', { name: 'Your submissions' });
    expect(within(list).getAllByRole('row')).toHaveLength(2);
    expect(within(list).getByText('QUEUED')).toBeVisible();
    expect(screen.queryByText('main.py')).not.toBeInTheDocument();
  });

  it('sends the same key and the same uploads again after a lost answer', async () => {
    const store = uploadStore();
    const made = submissions();
    let lose = true;
    const user = userEvent.setup();
    open(
      {},
      ...store.handlers,
      http.post(`${TASK_API}/submissions`, async ({ request }) => {
        if (!lose) return undefined;
        lose = false;
        made.bodies.push(
          (await request.clone().json()) as (typeof made.bodies)[number],
        );
        return HttpResponse.error();
      }),
      ...made.handlers,
    );

    await user.upload(await screen.findByLabelText('Your solution'), python());
    await user.click(screen.getByRole('button', { name: 'Submit' }));
    expect(await screen.findByText('Cannot reach Unicon')).toBeVisible();
    expect(screen.getByLabelText('Your solution: files chosen')).toHaveTextContent(
      'main.py',
    );

    await user.click(screen.getByRole('button', { name: 'Submit' }));
    expect(await screen.findByText('Submitted as #1.')).toBeVisible();
    expect(
      screen.getByText('Submitted as #1.').closest('[role="status"]'),
    ).not.toHaveClass(/_refused_/);
    expect(made.bodies).toHaveLength(2);
    expect(made.bodies[1]?.idempotency_key).toBe(made.bodies[0]?.idempotency_key);
    expect(store.seen.slots).toHaveLength(1);
  });

  it('asks for a choice before sending anything', async () => {
    const store = uploadStore();
    const user = userEvent.setup();
    open(
      {
        page: {
          inputs: [
            inputField(),
            inputField({
              id: 'language',
              type: 'enum',
              label: 'Language',
              options: [
                { id: 'python', name: 'Python' },
                { id: 'cpp', name: 'C++' },
              ],
            }),
          ],
        },
      },
      listing([]),
      ...store.handlers,
    );

    await user.upload(await screen.findByLabelText('Your solution'), python());
    // Each choice shows the name the server gives it.
    const choices = within(screen.getByRole('combobox', { name: 'Language' }));
    expect(choices.getByRole('option', { name: 'C++' })).toHaveValue('cpp');
    await user.click(screen.getByRole('button', { name: 'Submit' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Couldn’t submit');
    expect(alert).toHaveTextContent('Language: Choose one of Python, C++.');
    // A refusal is edged and titled as one, never like a submission made.
    expect(alert).toHaveClass(/_refused_/);
    expect(within(alert).getByText('Couldn’t submit')).toHaveClass(/_refusedTitle_/);
    expect(store.seen.slots).toHaveLength(0);
  });

  it('refuses files over their input’s size in the browser, before any upload', async () => {
    const store = uploadStore();
    const user = userEvent.setup();
    open(
      { page: { inputs: [inputField({ max_size: 4 })] } },
      listing([]),
      ...store.handlers,
    );

    await user.upload(await screen.findByLabelText('Your solution'), python());
    await user.click(screen.getByRole('button', { name: 'Submit' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Couldn’t submit');
    expect(alert).toHaveTextContent(
      'The files for this input may be at most 4 B in all.',
    );
    expect(alert).toHaveTextContent('Too large: Your solution');
    expect(store.seen.slots).toHaveLength(0);
  });

  it('sends a folder’s files by their paths inside it', async () => {
    const store = uploadStore();
    const made = submissions();
    const user = userEvent.setup();
    open(
      {
        page: {
          inputs: [
            inputField({ id: 'program', type: 'folder', label: 'Your program' }),
          ],
        },
      },
      ...store.handlers,
      ...made.handlers,
    );

    await user.upload(await screen.findByLabelText('Your program: a folder'), [
      inFolder('mine/Main.java', 'class Main {}'),
      inFolder('mine/lib/Util.java', 'class Util {}'),
    ]);
    expect(screen.getByLabelText('Your program: files chosen')).toHaveTextContent(
      'lib/Util.java',
    );
    await user.click(screen.getByRole('button', { name: 'Submit' }));

    expect(await screen.findByText('Submitted as #1.')).toBeVisible();
    expect(
      store.seen.slots.map((slot) => (slot as { filename: string }).filename),
    ).toEqual(['Main.java', 'lib/Util.java']);
    expect(made.bodies[0]?.inputs).toEqual({
      program: {
        uploads: [
          '00000000-0000-4000-8000-000000000001',
          '00000000-0000-4000-8000-000000000002',
        ],
      },
    });
  });

  it('sends a file again from the start when its connection is cut, then submits it', async () => {
    const store = uploadStore();
    const made = submissions();
    let puts = 0;
    let release = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    const user = userEvent.setup();
    open(
      {},
      http.put(`${DOOR_URL}:upload`, async () => {
        puts += 1;
        if (puts === 1) return HttpResponse.error();
        await held;
        return undefined;
      }),
      http.post(`${TASK_API}/uploads/:upload/complete`, ({ params }) =>
        store.seen.sent.some((sent) => sent.id === params['upload'])
          ? undefined
          : problem(409, 'upload_not_ready'),
      ),
      ...store.handlers,
      ...made.handlers,
    );

    await user.upload(await screen.findByLabelText('Your solution'), python());
    await user.click(screen.getByRole('button', { name: 'Submit' }));

    expect(await screen.findByRole('status', { name: 'Sending' })).toHaveTextContent(
      'The connection was cut, so the file is being sent again from the start.',
    );
    expect(screen.getByRole('progressbar')).toBeVisible();
    release();

    expect(await screen.findByText('Submitted as #1.')).toBeVisible();
    expect(puts).toBe(2);
    expect(store.seen.slots).toHaveLength(1);
    expect(store.seen.sent).toEqual([
      { id: '00000000-0000-4000-8000-000000000001', bytes: 9 },
    ]);
    expect(made.bodies[0]?.inputs).toMatchObject({
      submission: { uploads: ['00000000-0000-4000-8000-000000000001'] },
    });
  });

  it('gives a cut upload up after three sends, and keeps the file', async () => {
    const store = uploadStore();
    const made = submissions();
    let puts = 0;
    const user = userEvent.setup();
    open(
      {},
      http.put(`${DOOR_URL}:upload`, () => {
        puts += 1;
        return HttpResponse.error();
      }),
      http.post(`${TASK_API}/uploads/:upload/complete`, () =>
        problem(409, 'upload_not_ready'),
      ),
      ...store.handlers,
      ...made.handlers,
    );

    await user.upload(await screen.findByLabelText('Your solution'), python());
    await user.click(screen.getByRole('button', { name: 'Submit' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The upload did not go through',
    );
    expect(puts).toBe(3);
    expect(screen.getByRole('button', { name: 'Remove main.py' })).toBeVisible();
    expect(made.bodies).toHaveLength(0);
  });

  it('reports a refused upload as one that did not go through, with nothing half sent', async () => {
    const store = uploadStore();
    const made = submissions();
    let puts = 0;
    const user = userEvent.setup();
    open(
      {},
      http.put(`${DOOR_URL}:upload`, () => {
        puts += 1;
        return new HttpResponse(null, { status: 403 });
      }),
      ...store.handlers,
      ...made.handlers,
    );

    await user.upload(await screen.findByLabelText('Your solution'), python());
    await user.click(screen.getByRole('button', { name: 'Submit' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The upload did not go through');
    expect(alert).toHaveTextContent('may have changed since it was chosen');
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove main.py' })).toBeVisible();
    expect(store.seen.completed).toHaveLength(0);
    expect(made.bodies).toHaveLength(0);
    expect(puts).toBe(1);
  });

  it('sends the file again after the server says that upload cannot be used, and keeps it', async () => {
    const store = uploadStore();
    let code = 'task_closed';
    const user = userEvent.setup();
    open(
      {},
      listing([]),
      ...store.handlers,
      http.post(`${TASK_API}/submissions`, () =>
        problem(
          409,
          code,
          code === 'task_closed' ? { reason: 'closed' } : { uploads: ['x'] },
        ),
      ),
    );
    await user.upload(await screen.findByLabelText('Your solution'), python());

    await user.click(screen.getByRole('button', { name: 'Submit' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t submit');
    expect(store.seen.slots).toHaveLength(1);

    code = 'upload_not_yours';
    await user.click(screen.getByRole('button', { name: 'Submit' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t submit');
    expect(store.seen.slots).toHaveLength(1);

    code = 'task_closed';
    await user.click(screen.getByRole('button', { name: 'Submit' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t submit');
    expect(screen.getByLabelText('Your solution: files chosen')).toHaveTextContent(
      'main.py',
    );
    expect(store.seen.slots).toHaveLength(2);
  });

  const EARLIER: [string, ReturnType<typeof http.post>, string, string][] = [
    [
      'the slot',
      http.post(`${TASK_API}/uploads`, () =>
        problem(413, 'too_large', { limit: 1024, input: 'submission' }),
      ),
      'Couldn’t submit',
      'too_large detail',
    ],
    [
      'the completion',
      http.post(`${TASK_API}/uploads/:upload/complete`, () =>
        problem(409, 'upload_not_ready', { uploads: ['x'] }),
      ),
      'Couldn’t submit',
      'upload_not_ready detail',
    ],
    [
      'an upload the forge does not hold',
      http.post(`${TASK_API}/uploads/:upload/complete`, ({ params }) =>
        HttpResponse.json({
          id: String(params['upload']),
          input: 'submission',
          filename: 'main.py',
          content_type: null,
          size: 9,
          sha256: 'a'.repeat(64),
          status: 'waiting',
        }),
      ),
      'A file did not arrive as it was sent',
      'Unicon did not receive the file as it was sent.',
    ],
  ];

  it.each(EARLIER)(
    'says a refusal at %s in words and leaves no file half sent',
    async (_, refusing, title, sentence) => {
      const store = uploadStore();
      const made = submissions();
      const user = userEvent.setup();
      open({}, refusing, ...store.handlers, ...made.handlers);

      await user.upload(await screen.findByLabelText('Your solution'), python());
      await user.click(screen.getByRole('button', { name: 'Submit' }));

      const alert = await screen.findByRole('alert');
      expect(alert).toHaveTextContent(title);
      expect(alert).toHaveTextContent(sentence);
      expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
      expect(screen.queryByText('Sending your files.')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Remove main.py' })).toBeEnabled();
      expect(made.bodies).toHaveLength(0);
    },
  );

  it('offers no submit on a task that takes nothing from the contestant', async () => {
    open({ page: { inputs: [] } }, listing([]));

    expect(
      await screen.findByText('This task takes nothing to submit from this page.'),
    ).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Submit' })).not.toBeInTheDocument();
  });

  it('offers no panel on a task that is closed, and still lists the submissions', async () => {
    open(
      {
        page: {
          release: { released: true, visible: true, open: false, closed: 'closed' },
        },
      },
      listing([submission(1, gradedSamples)]),
    );

    expect(
      await screen.findByRole('table', { name: 'Your submissions' }),
    ).toBeVisible();
    expect(screen.queryByRole('form', { name: 'Submit' })).not.toBeInTheDocument();
  });

  it.each([
    [
      'waits for approval',
      registration(),
      'You can submit once your registration is approved.',
    ],
    [
      'may register',
      entry(),
      'You can submit once you register for the contest, on its page.',
    ],
    [
      'is refused by the contest’s email rule',
      entry({
        can_register: false,
        refused: {
          code: 'domain_not_allowed',
          detail: 'This contest takes only some email addresses, and not yours.',
        },
      }),
      'Only the contest’s entrants can submit to this task.',
    ],
  ])(
    'says what is true for a reader who %s, not an approved entrant',
    async (_, mine, said) => {
      open(
        {
          page: {
            release: {
              released: true,
              visible: true,
              open: false,
              closed: 'not_approved',
            },
          },
        },
        listing([]),
        http.get(`${CONTEST_API}/home`, () =>
          HttpResponse.json(home({ registration: mine })),
        ),
      );

      expect(await screen.findByText(said)).toBeVisible();
      expect(screen.queryByRole('form', { name: 'Submit' })).not.toBeInTheDocument();
    },
  );
});

describe('the submissions list', () => {
  withFakeTimers();

  it('follows a queued submission until its outcome comes back', async () => {
    const fresh = (graded: GradingResult) => ({
      ...submission(1, graded),
      submitted_at: new Date(Date.now() - 2_000).toISOString(),
    });
    const turns = [
      [fresh(grading())],
      [fresh(grading({ status: 'grading' }))],
      [fresh(gradedSamples)],
    ];
    let asked = 0;
    open(
      {},
      agreeingClock,
      http.get(`${TASK_API}/submissions`, () => {
        const answer = turns[Math.min(asked, turns.length - 1)];
        asked += 1;
        return HttpResponse.json(answer);
      }),
    );

    const list = await screen.findByRole('table', { name: 'Your submissions' });
    expect(await within(list).findByText('QUEUED')).toBeVisible();
    await passTime(2_000);
    expect(await within(list).findByText('GRADING')).toBeVisible();
    await passTime(2_000);
    expect(await within(list).findByText('GRADED')).toBeVisible();
    expect(
      screen
        .getAllByRole('status')
        .some((region) => region.textContent === 'Submission #1: GRADED.'),
    ).toBe(true);

    const settled = asked;
    await passTime(10_000);
    expect(asked).toBe(settled);
  });

  it('shows a cancelled submission with the organisers’ sentence and stops following it', async () => {
    const fresh = (graded: GradingResult) => ({
      ...submission(1, graded),
      submitted_at: new Date(Date.now() - 2_000).toISOString(),
    });
    const turns = [
      [fresh(grading({ status: 'grading' }))],
      [
        fresh(
          grading({
            status: 'cancelled',
            reason: 'The checker crashed on every test.',
          }),
        ),
      ],
    ];
    let asked = 0;
    open(
      {},
      agreeingClock,
      http.get(`${TASK_API}/submissions`, () => {
        const answer = turns[Math.min(asked, turns.length - 1)];
        asked += 1;
        return HttpResponse.json(answer);
      }),
    );

    const list = await screen.findByRole('table', { name: 'Your submissions' });
    expect(await within(list).findByText('GRADING')).toBeVisible();
    await passTime(2_000);
    expect(await within(list).findByText('CANCELLED')).toBeVisible();
    expect(within(list).getByText('The checker crashed on every test.')).toBeVisible();

    const settled = asked;
    await passTime(10_000);
    expect(asked).toBe(settled);
  });

  it('lists the newest first, each with where it stands', async () => {
    open(
      {},
      listing([
        submission(1, gradedSamples),
        submission(2, grading({ status: 'cancelled' })),
        submission(3, grading({ status: 'over_limit' })),
        submission(4, grading({ status: 'grading' })),
      ]),
    );

    const list = await screen.findByRole('table', { name: 'Your submissions' });
    const rows = within(list).getAllByRole('row').slice(1);
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^#4.*GRADING$/),
      expect.stringMatching(/^#3.*OVER THE LIMIT/),
      expect.stringMatching(/^#2.*CANCELLED$/),
      expect.stringMatching(/^#1.*GRADED$/),
    ]);
  });

  it('says what each submission came to beside its status, nothing while none of it is shown', async () => {
    const valued = grading({
      status: 'graded',
      run_values: [
        {
          name: 'score',
          number: '7.50',
          text: null,
          outcome: null,
          waiting: false,
          self_reported: false,
          show: null,
          facts: null,
          runs: null,
          values: null,
          error: null,
        },
      ],
    });
    open(
      {},
      listing([
        submission(1, gradedSamples),
        submission(2, grading({ status: 'graded', compiled: 0 })),
        submission(3, valued),
        submission(4, grading({ status: 'queued' })),
      ]),
    );

    const list = await screen.findByRole('table', { name: 'Your submissions' });
    expect(within(list).getByRole('columnheader', { name: 'Result' })).toBeVisible();
    const cells = within(list)
      .getAllByRole('row')
      .slice(1)
      .map((row) => [...row.children].slice(2).map((cell) => cell.textContent));
    expect(cells).toEqual([
      ['QUEUED', ''],
      ['GRADED', `score: ${formatExact('7.50')}`],
      ['GRADED', 'Did not compile'],
      ['GRADED', ''],
    ]);
    expect(within(list).queryByRole('columnheader', { name: 'Points' })).toBeNull();
  });

  it('leaves points out of the list on a task that gives none', async () => {
    open({}, listing([submission(1, gradedSamples)]));

    const list = await screen.findByRole('table', { name: 'Your submissions' });
    expect(within(list).queryByRole('columnheader', { name: 'Points' })).toBeNull();
  });
});

describe('a submission opened from the list, nothing of it shown yet', () => {
  it('says no points are shown yet and when they are, never a shown 0', async () => {
    const hidden = grading({ ...gradedSamples });
    const user = userEvent.setup();
    open({ graded: hidden });

    await user.click(await screen.findByRole('link', { name: '#1' }));

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    expect(detail).not.toHaveTextContent(/points/);
  });
});

describe('a submission opened from the list', () => {
  it('shows each run by its group with what it reported, and reads the log written once when opened', async () => {
    const user = userEvent.setup();
    open(
      { graded: gradedSamples },
      http.get(`${TASK_API}/submissions/:number/text`, () =>
        HttpResponse.text('Compiled cleanly.'),
      ),
    );

    await user.click(await screen.findByRole('link', { name: '#1' }));

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    const samples = await within(detail).findByRole('region', {
      name: 'Group samples',
    });
    expect(within(samples).getAllByRole('row')).toHaveLength(3);
    expect(
      within(samples).getByRole('columnheader', { name: 'Run time (ms)' }),
    ).toBeVisible();
    expect(within(samples).getByRole('cell', { name: '12' })).toBeVisible();
    expect(
      within(samples).getByRole('columnheader', { name: 'Memory used (KB)' }),
    ).toBeVisible();
    expect(
      within(samples).getAllByRole('cell', { name: formatExact('2048') }),
    ).not.toHaveLength(0);
    expect(detail).not.toHaveTextContent(/points/);

    await user.click(within(detail).getByRole('button', { name: 'Show log' }));
    expect(await within(detail).findByLabelText('log')).toHaveTextContent(
      'Compiled cleanly.',
    );
  });

  it('shows a cancelled one as cancelled, in the organisers’ words', async () => {
    const cancelled = grading({
      status: 'cancelled',
      reason: 'The checker crashed on every test.',
    });
    const user = userEvent.setup();
    open({ graded: cancelled });

    await user.click(await screen.findByRole('link', { name: '#1' }));

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    expect(
      await within(detail).findByText(
        'Cancelled by the organisers: The checker crashed on every test.',
      ),
    ).toBeVisible();
    expect(within(detail).getByText('CANCELLED')).toBeVisible();
    expect(within(detail).getByText(/does not count against the task/)).toBeVisible();
  });

  it('shows, opened, what a delayed grading gave beside its delay, a value on a failed run being checked', async () => {
    const delayed = grading({
      status: 'delayed',
      run_values: [
        {
          name: 'score',
          number: null,
          text: null,
          outcome: null,
          waiting: true,
          self_reported: false,
          show: 'always',
          facts: null,
          runs: null,
          values: null,
          error: null,
        },
      ],
      runs: gradedSamples.runs,
    });
    open({ graded: delayed, at: `${PAGE}?submission=1` });

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    expect(await within(detail).findByText('GRADING DELAYED')).toBeVisible();
    expect(within(detail).getByRole('region', { name: 'Group samples' })).toBeVisible();
    expect(within(detail).getByLabelText('Values')).toHaveTextContent(
      /score.*being checked/i,
    );
  });

  it('says a submission past the limit was not graded and why, in its row and opened, with no points', async () => {
    const over = grading({ status: 'over_limit', limit: 10 });
    open({ graded: over, at: `${PAGE}?submission=1` });

    const sentence =
      'Not graded: you had reached the limit of 10 submissions for this task.';
    const list = await screen.findByRole('table', { name: 'Your submissions' });
    const [, row] = within(list).getAllByRole('row');
    expect(row).toHaveTextContent(`OVER THE LIMIT${sentence}`);
    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    expect(await within(detail).findByText('OVER THE LIMIT')).toBeVisible();
    expect(within(detail).getByText(sentence)).toBeVisible();
    expect(
      within(detail).getByText('It has no result and counts on no leaderboard.'),
    ).toBeVisible();
    expect(within(detail).queryByRole('table')).toBeNull();
    expect(within(detail).queryByText(/points/)).toBeNull();
  });

  it('says nothing of the limit for a cancel that carries no sentence', async () => {
    const cancelled = grading({ status: 'cancelled', reason: null });
    open({ graded: cancelled, at: `${PAGE}?submission=1` });

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    expect(
      await within(detail).findByText('Cancelled by the organisers.'),
    ).toBeVisible();
    expect(within(detail).queryByText(/does not count against/)).toBeNull();
  });

  it('says a submission graded again in an entrant’s words, not as an attempt', async () => {
    const again = { ...gradedSamples, attempt: 3 };
    open({ graded: again, at: `${PAGE}?submission=1` });

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    expect(await within(detail).findByText('Graded again')).toBeVisible();
    expect(detail).not.toHaveTextContent(/attempt/i);
  });

  it('lists the files it was made with, each a download through the door', async () => {
    open(
      { graded: gradedSamples, at: `${PAGE}?submission=1` },
      http.get(`${TASK_API}/submissions/:number/files`, () =>
        HttpResponse.json({
          number: 1,
          inputs: {
            submission: { files: [sent('files/submission/my main.py')], value: null },
            language: { files: [], value: 'python' },
          },
        }),
      ),
    );

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    const files = await within(detail).findByRole('list', { name: 'Files' });
    expect(within(files).getByRole('link', { name: 'my main.py' })).toHaveAttribute(
      'href',
      '/-/downloads/acme/spring/sum/1/files/submission/my%20main.py',
    );
    expect(within(files).getAllByRole('link')).toHaveLength(1);
  });

  it('names each file with its input, and lists each value given', async () => {
    open(
      { graded: gradedSamples, at: `${PAGE}?submission=1` },
      http.get(`${TASK_API}/submissions/:number/files`, () =>
        HttpResponse.json({
          number: 1,
          inputs: {
            program: { files: [sent('files/program/main.c')], value: null },
            checker: { files: [sent('files/checker/main.c')], value: null },
            language: { files: [], value: 'cpp' },
            n: { files: [], value: '5' },
            strict: { files: [], value: true },
          },
        }),
      ),
    );

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    const files = await within(detail).findByRole('list', { name: 'Files' });
    expect(
      within(files)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['program: main.c', 'checker: main.c']);
    const given = within(detail).getByRole('list', { name: 'Values given' });
    expect(
      within(given)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['language: cpp', 'n: 5', 'strict: true']);
  });

  it('names each input as the form does, by its label, its key only for an input the task no longer has (M13), and a choice by its name', async () => {
    open(
      {
        page: {
          inputs: [inputField(), inputField({ ...languageField, label: 'Language' })],
        },
        graded: gradedSamples,
        at: `${PAGE}?submission=1`,
      },
      http.get(`${TASK_API}/submissions/:number/files`, () =>
        HttpResponse.json({
          number: 1,
          inputs: {
            submission: { files: [sent('files/submission/main.py')], value: null },
            language: { files: [], value: 'python' },
            old: { files: [], value: '3' },
          },
        }),
      ),
    );

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    const files = await within(detail).findByRole('list', { name: 'Files' });
    expect(
      within(files)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['Your solution: main.py']);
    const given = within(detail).getByRole('list', { name: 'Values given' });
    expect(
      within(given)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['Language: Python', 'old: 3']);
  });

  it('shows each part of an input given in parts under it, by its row’s title or Part n', async () => {
    open(
      {
        page: {
          inputs: [
            inputField({
              id: 'out',
              label: 'Outputs',
              parts: [
                { title: 'Small', max_size: 1024 },
                { title: null, max_size: 1024 },
              ],
            }),
            inputField({
              id: 'n',
              type: 'number',
              label: 'Answers',
              parts: [
                { title: 'Small', max_size: 0 },
                { title: null, max_size: 0 },
              ],
            }),
          ],
        },
        graded: gradedSamples,
        at: `${PAGE}?submission=1`,
      },
      http.get(`${TASK_API}/submissions/:number/files`, () =>
        HttpResponse.json({
          number: 1,
          inputs: {
            out: {
              files: [],
              value: null,
              parts: {
                '2': { files: [sent('files/out/2/b.txt')], value: null },
                '1': { files: [sent('files/out/1/a.txt')], value: null },
              },
            },
            n: { files: [], value: null, parts: { '1': { files: [], value: '5' } } },
          },
        }),
      ),
    );

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    const files = await within(detail).findByRole('list', { name: 'Files' });
    expect(
      within(files)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['Outputs, Small: 1/a.txt', 'Outputs, Part 2: 2/b.txt']);
    expect(within(files).getAllByRole('link')[1]).toHaveAttribute(
      'href',
      '/-/downloads/acme/spring/sum/1/files/out/2/b.txt',
    );
    const given = within(detail).getByRole('list', { name: 'Values given' });
    expect(within(given).getByRole('listitem')).toHaveTextContent('Answers, Small: 5');
  });

  it('names each file by its path under its input, so files of one name differ', async () => {
    open(
      { graded: gradedSamples, at: `${PAGE}?submission=1` },
      http.get(`${TASK_API}/submissions/:number/files`, () =>
        HttpResponse.json({
          number: 1,
          inputs: {
            out: {
              files: [sent('files/out/main/1.txt'), sent('files/out/samples/1.txt')],
              value: null,
            },
            program: { files: [sent('files/program/src/io.c')], value: null },
          },
        }),
      ),
    );

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    const files = await within(detail).findByRole('list', { name: 'Files' });
    expect(
      within(files)
        .getAllByRole('link')
        .map((link) => [link.textContent, link.getAttribute('href')]),
    ).toEqual([
      ['main/1.txt', '/-/downloads/acme/spring/sum/1/files/out/main/1.txt'],
      ['samples/1.txt', '/-/downloads/acme/spring/sum/1/files/out/samples/1.txt'],
      ['src/io.c', '/-/downloads/acme/spring/sum/1/files/program/src/io.c'],
    ]);
  });

  it('shows a graded submission’s log as text, never as markup', async () => {
    const stopped = grading({
      status: 'graded',
      once: { reports: {}, outcomes: {}, texts: { log: { name: null, output: null } } },
    });
    const user = userEvent.setup();
    open(
      { graded: stopped, at: `${PAGE}?submission=1` },
      http.get(`${TASK_API}/submissions/:number/text`, () =>
        HttpResponse.text('<img src=x onerror="alert(1)">'),
      ),
    );

    const detail = await screen.findByRole('region', { name: 'Submission 1' });
    expect(await within(detail).findByText('GRADED')).toBeVisible();
    await user.click(within(detail).getByRole('button', { name: 'Show log' }));
    expect(await within(detail).findByLabelText('log')).toHaveTextContent(
      '<img src=x onerror="alert(1)">',
    );
    expect(document.querySelector('img[src="x"]')).toBeNull();
    expect(within(detail).queryByRole('table')).toBeNull();
  });
});

describe('the submit panel with fake timers', () => {
  withFakeTimers();

  it('keeps the submit button busy while the file is sent, so a second click does nothing', async () => {
    const store = uploadStore();
    const made = submissions();
    let release: () => void = () => {};
    const user = fakeTimerUser();
    open(
      {},
      http.put(`${DOOR_URL}:upload`, async () => {
        await new Promise<void>((resolve) => {
          release = resolve;
        });
        return new HttpResponse(null, { status: 200 });
      }),
      ...store.handlers,
      ...made.handlers,
    );

    await user.upload(await screen.findByLabelText('Your solution'), python());
    await user.click(screen.getByRole('button', { name: 'Submit' }));
    expect(await screen.findByText('Sending your files.')).toBeVisible();
    expect(screen.getByRole('progressbar', { name: 'main.py sent' })).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'Submit' }));

    release();
    expect(await screen.findByText('Submitted as #1.')).toBeVisible();
    expect(made.bodies).toHaveLength(1);
  });
});
