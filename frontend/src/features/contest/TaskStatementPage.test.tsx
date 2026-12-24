import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse, type RequestHandler } from 'msw';
import type { TaskPage } from '@/api/schema';
import { formatDateTime, formatWhen } from '@/lib/time';
import { renderApp } from '@/test/render';
import userEvent from '@/test/user-event';
import { problem, server, signedIn } from '@/test/server';
import {
  CONTEST_API,
  home,
  noSubmissions,
  registration,
  PUBLIC_API,
  TASK_API,
  taskPage,
} from '@/test/contestant';
import { fakeLiveStream, openStream, realLiveStream } from '@/test/live';
import { passTime, withFakeTimers } from '@/test/timers';

const PAGE = '/contests/acme/spring/tasks/sum';

/**
 * The task page for someone signed in, the task read with `page` over the
 * usual one. A handler given wins over that read.
 */
function open(page: Partial<TaskPage> = {}, ...handlers: RequestHandler[]) {
  server.use(
    signedIn,
    noSubmissions,
    ...handlers,
    http.get(`${TASK_API}/page`, () => HttpResponse.json({ ...taskPage, ...page })),
  );
  return renderApp(PAGE);
}

describe('a task page for a signed-in person', () => {
  it('renders the statement as Markdown and lists its times and limits', async () => {
    open({ due: '2026-09-12T10:15:00Z' });

    expect(
      await screen.findByRole('heading', { name: 'A. Sum of Two', level: 1 }),
    ).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Sum', level: 2 })).toBeVisible();
    expect(screen.getByText('sum', { selector: 'strong' })).toBeVisible();
    const list = screen.getByLabelText('Limits');
    expect(within(list).getByText('50 in all')).toBeVisible();
    expect(within(list).getByText('At most 1 in any 30 seconds')).toBeVisible();
    expect(
      within(list).getByText(formatDateTime('2026-09-12T10:15:00Z')),
    ).toBeVisible();
    expect(
      within(list).getByText(formatDateTime('2026-09-12T10:30:00Z')),
    ).toBeVisible();
    expect(within(list).getByText('Due')).toBeVisible();
    expect(within(list).getByText('Closes')).toBeVisible();
    expect(within(list).queryByText('Worth')).toBeNull();
    expect(screen.getByRole('link', { name: 'Back to the contest' })).toHaveAttribute(
      'href',
      '/contests/acme/spring',
    );
  });

  it('leads an organiser of the contest back to organising it', async () => {
    open(
      {},
      http.get(`${CONTEST_API}/home`, () =>
        HttpResponse.json({ ...home(), organises: true }),
      ),
    );

    expect(
      await screen.findByRole('link', { name: 'Back to organising' }),
    ).toHaveAttribute('href', '/orgs/acme/contests/spring');
  });

  it.each([
    ['not_released', 'This task is not released yet.'],
    ['archived', 'The contest is archived, so its tasks take no submissions.'],
    [
      'closed',
      'This task has closed for you, so it takes no more submissions from you.',
    ],
    ['not_approved', 'You can submit once your registration is approved.'],
  ] as const)(
    'says in the panel’s place why it takes nothing, %s',
    async (closed, said) => {
      open(
        {
          release: {
            released: closed !== 'not_released',
            visible: true,
            open: false,
            closed,
          },
        },
        // Someone whose registration waits for approval.
        http.get(`${CONTEST_API}/home`, () =>
          HttpResponse.json(home({ registration: registration() })),
        ),
      );

      const why = await screen.findByRole('status', { name: 'Why you cannot submit' });
      await waitFor(() => expect(why).toHaveTextContent(said));
      expect(screen.queryByRole('form', { name: 'Submit' })).not.toBeInTheDocument();
    },
  );

  it("counts down to the row's due and close, extension included, by the server's clock", async () => {
    open({ due: '2026-09-12T10:15:00Z', closes: '2026-09-12T10:45:00Z' });

    const timer = await screen.findByRole('timer', { name: 'Task countdown' });
    await waitFor(() => expect(timer).toHaveTextContent(/Due in (14m 5\ds|15m 00s)/));
    expect(timer).toHaveTextContent(/Closes in (44m 5\ds|45m 00s)/);
    expect(timer).not.toHaveTextContent("this device's clock");
  });

  it('counts right again within a minute of this device’s clock being corrected', async () => {
    vi.useFakeTimers({
      shouldAdvanceTime: true,
      now: Date.parse('2026-09-12T10:05:00Z'),
    });
    onTestFinished(() => void vi.useRealTimers());
    let server = Date.parse('2026-09-12T10:00:00Z');
    open(
      { due: null, closes: '2026-09-12T10:45:00Z' },
      http.get('/api/v1/time', () =>
        HttpResponse.json({ now: new Date(server).toISOString() }),
      ),
    );
    const timer = await screen.findByRole('timer', { name: 'Task countdown' });
    await waitFor(() => expect(timer).toHaveTextContent(/Closes in 4[45]m/));

    vi.setSystemTime(server);
    server += 60_000;
    await passTime(60_000);
    await waitFor(() =>
      expect(timer).toHaveTextContent(/Closes in (43m 5\ds|44m 00s)/),
    );
  });

  it('puts the time left at the top, saying when each falls before the server’s time is in', async () => {
    let answer = () => undefined as void;
    const asked = new Promise<void>((resolve) => {
      answer = resolve;
    });
    open(
      { due: '2026-09-12T10:15:00Z', closes: '2026-09-12T10:45:00Z' },
      http.get('/api/v1/time', async () => {
        await asked;
        return HttpResponse.json({ now: '2026-09-12T10:00:00Z' });
      }),
    );

    const timer = await screen.findByRole('timer', { name: 'Task countdown' });
    const title = screen.getByRole('heading', { name: 'A. Sum of Two', level: 1 });
    const statement = screen.getByRole('heading', { name: 'Sum', level: 2 });
    expect(title.compareDocumentPosition(timer)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(timer.compareDocumentPosition(statement)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(timer).toHaveTextContent(
      `Due at ${formatWhen(new Date('2026-09-12T10:15:00Z'))}`,
    );
    expect(timer).toHaveTextContent(
      `Closes at ${formatWhen(new Date('2026-09-12T10:45:00Z'))}`,
    );
    answer();
    await waitFor(() => expect(timer).toHaveTextContent(/Due in (14m 5\ds|15m 00s)/));
  });

  it('links to asking the organisers about the task', async () => {
    open();

    expect(
      await screen.findByRole('link', { name: 'Ask a question about this task' }),
    ).toHaveAttribute('href', '/contests/acme/spring/questions?task=sum');
  });

  it('offers no question to someone not approved yet', async () => {
    open({
      release: { released: true, visible: true, open: false, closed: 'not_approved' },
    });

    await screen.findByRole('heading', { name: 'A. Sum of Two', level: 1 });
    expect(
      screen.queryByRole('link', { name: 'Ask a question about this task' }),
    ).toBeNull();
  });

  it("says it counts by the device's clock when the server's time did not come in", async () => {
    open(
      {},
      http.get('/api/v1/time', () => problem(404, 'not_found')),
    );

    const timer = await screen.findByRole('timer', { name: 'Task countdown' });
    await waitFor(() =>
      expect(timer).toHaveTextContent(
        "Counted by this device's clock, since Unicon's time could not be read.",
      ),
    );
  });

  it('says a submission past the due is late, and still takes it', async () => {
    open({ due: '2026-09-12T09:50:00Z' });

    const timer = await screen.findByRole('timer', { name: 'Task countdown' });
    await waitFor(() =>
      expect(timer).toHaveTextContent('Past due: a submission now counts as late.'),
    );
    expect(timer).toHaveTextContent(/Closes in (29m 5\ds|30m 00s)/);
    expect(screen.getByRole('form', { name: 'Submit' })).toBeVisible();
  });

  it('leaves out raw HTML an organiser wrote into the statement', async () => {
    const { container } = open({
      statement: 'Before <img src=x onerror="alert(1)"> after\n',
    });

    expect(await screen.findByText(/Before/)).toBeVisible();
    expect(container.querySelector('img[src="x"]')).toBeNull();
  });

  it('shows an image as a link to it and opens links out of the site apart', async () => {
    const { container } = open({
      statement:
        '![a diagram](http://elsewhere.test/d.png) and [a guide](https://guide.test)\n',
    });

    const picture = await screen.findByRole('link', { name: 'a diagram' });
    expect(picture).toHaveAttribute('href', 'http://elsewhere.test/d.png');
    expect(container.querySelector('main img')).toBeNull();
    const guide = screen.getByRole('link', { name: 'a guide' });
    expect(guide).toHaveAttribute('target', '_blank');
    expect(guide).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('links to the task’s own files at its route, in a tab of their own', async () => {
    open({ statement: 'Get the [starter code](public/starter.zip).' });

    const link = await screen.findByRole('link', { name: 'starter code' });
    expect(link).toHaveAttribute(
      'href',
      '/api/v1/orgs/acme/contests/spring/tasks/sum/public/starter.zip',
    );
    expect(link).toHaveAttribute('target', '_blank');
  });

  it('draws the task’s own pictures from its route, and keeps any other image a link', async () => {
    const { container } = open({
      statement: [
        '![the tree](public/tree.png)',
        '![the graph](./public/figures/graph%201.svg)',
        '![outside](public/../task.yaml)',
        '![from afar](https://elsewhere.test/public/d.png)',
      ].join('\n\n'),
    });

    const tree = await screen.findByRole('img', { name: 'the tree' });
    expect(tree).toHaveAttribute(
      'src',
      '/api/v1/orgs/acme/contests/spring/tasks/sum/public/tree.png',
    );
    expect(screen.getByRole('img', { name: 'the graph' })).toHaveAttribute(
      'src',
      '/api/v1/orgs/acme/contests/spring/tasks/sum/public/figures/graph%201.svg',
    );
    expect(screen.getByRole('link', { name: 'outside' })).toBeVisible();
    expect(screen.getByRole('link', { name: 'from afar' })).toHaveAttribute(
      'href',
      'https://elsewhere.test/public/d.png',
    );
    expect(container.querySelectorAll('main img')).toHaveLength(2);
  });

  it('says in words that a task not released, or taken out of the contest, is not there', async () => {
    open(
      {},
      http.get(`${TASK_API}/page`, () => problem(404, 'not_found')),
    );

    expect(
      await screen.findByRole('heading', { name: 'Task not found' }),
    ).toBeVisible();
    expect(
      screen.getByText(
        'It is not released yet, the organisers took it out of the contest, or the address is wrong. The contest’s page lists the tasks you can open.',
      ),
    ).toBeVisible();
    expect(screen.getByRole('link', { name: 'Back to the contest' })).toHaveAttribute(
      'href',
      '/contests/acme/spring',
    );
    expect(screen.queryByText(/not_found/)).toBeNull();
  });
});

describe('what a task page shows of its show', () => {
  it('lists the runs and settings the task shows, each file through its own route', async () => {
    open(
      {
        runs: [
          {
            group: 'samples',
            place: 1,
            key: { input: { file: 'samples/1.in' } },
          },
        ],
        shown_inputs: { time_limit: 2 },
      },
      http.get(`${TASK_API}/runs/:group/:place/inputs/:name`, ({ params }) =>
        HttpResponse.json({
          files: [
            {
              path: null,
              download: `/-/downloads/${String(params.group)}/${String(params.place)}/${String(params.name)}`,
            },
          ],
        }),
      ),
    );

    const samples = await screen.findByRole('region', { name: 'Group samples' });
    expect(samples).toHaveTextContent('Run 11.in');
    expect(screen.getByLabelText('Inputs')).toHaveTextContent('time_limit2');
    await userEvent.click(
      within(samples).getByRole('button', { name: 'Files of input, samples Run 1' }),
    );
    expect(await within(samples).findByRole('link', { name: '1.in' })).toHaveAttribute(
      'href',
      '/-/downloads/samples/1/input',
    );
  });

  it('shows nothing of it when the task shows nothing before a submission', async () => {
    open();
    expect(await screen.findByLabelText('Limits')).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'Runs' })).toBeNull();
  });

  it('lists them for a visitor too', async () => {
    server.use(
      http.get(`${PUBLIC_API}/:org/:contest/tasks/:task`, () =>
        HttpResponse.json({
          task: { name: 'sum', label: 'A', title: 'Sum of Two' },
          statement: 'Add two numbers.\n',
          runs: [{ group: 'all', place: 2, key: { grid: { file: 'big.txt' } } }],
          shown_inputs: {},
        }),
      ),
    );
    renderApp(PAGE);
    expect(await screen.findByRole('region', { name: 'Group all' })).toHaveTextContent(
      'Run 2big.txt',
    );
  });
});

describe('a task page as the task opens', () => {
  withFakeTimers();

  it('brings the panel back once the task is open', async () => {
    let asked = 0;
    open(
      {},
      http.get(`${TASK_API}/page`, () => {
        asked += 1;
        return HttpResponse.json(
          asked === 1
            ? {
                ...taskPage,
                release: {
                  released: false,
                  visible: true,
                  open: false,
                  closed: 'not_released',
                },
              }
            : taskPage,
        );
      }),
    );

    expect(
      await screen.findByRole('status', { name: 'Why you cannot submit' }),
    ).toHaveTextContent('This task is not released yet.');

    await passTime(60_000);

    expect(await screen.findByRole('form', { name: 'Submit' })).toBeVisible();
    expect(screen.queryByRole('status', { name: 'Why you cannot submit' })).toBeNull();
  });
});

describe('a task page while the live stream is open and says nothing', () => {
  beforeEach(fakeLiveStream);
  afterEach(() => {
    realLiveStream();
    vi.useRealTimers();
  });

  function counted(page: Partial<TaskPage>) {
    const asked = { count: 0 };
    open(
      {},
      http.get(`${TASK_API}/page`, () => {
        asked.count += 1;
        return HttpResponse.json({ ...taskPage, ...page });
      }),
    );
    return asked;
  }

  it('is read again every minute', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const asked = counted({});
    await screen.findByRole('form', { name: 'Submit' });
    openStream();
    expect(asked.count).toBe(1);
    await passTime(60_000);
    expect(asked.count).toBe(2);
  });

  it('is read again soon after it falls due and closes, not by everyone at once', async () => {
    vi.spyOn(Math, 'random').mockReturnValue(0.5);
    onTestFinished(() => void vi.restoreAllMocks());
    vi.useFakeTimers({
      shouldAdvanceTime: true,
      now: Date.parse('2026-09-12T10:14:50Z'),
    });
    server.use(
      http.get('/api/v1/time', () =>
        HttpResponse.json({ now: new Date().toISOString() }),
      ),
    );
    const asked = counted({
      due: '2026-09-12T10:15:00Z',
      closes: '2026-09-12T10:15:20Z',
    });
    const timer = await screen.findByRole('timer', { name: 'Task countdown' });
    await waitFor(() => expect(timer).toHaveTextContent(/Due in/));
    openStream();
    expect(asked.count).toBe(1);
    await passTime(12_000);
    expect(asked.count).toBe(1);
    await passTime(2_000);
    expect(asked.count).toBe(2);
    await passTime(17_000);
    expect(asked.count).toBe(2);
    await passTime(2_000);
    expect(asked.count).toBe(3);
  });
});

describe('a task page for a visitor', () => {
  it('shows a released statement of a public contest', async () => {
    server.use(
      http.get(`${PUBLIC_API}/:org/:contest/tasks/:task`, () =>
        HttpResponse.json({
          task: { name: 'sum', label: 'A', title: 'Sum of Two' },
          runs: [],
          shown_inputs: {},
          statement: 'Add two numbers.\n',
        }),
      ),
    );
    renderApp(PAGE);

    expect(
      await screen.findByRole('heading', { name: 'A. Sum of Two', level: 1 }),
    ).toBeVisible();
    expect(screen.getByText('Add two numbers.')).toBeVisible();
    expect(screen.queryByLabelText('Limits')).not.toBeInTheDocument();
  });

  it('draws the task’s own pictures for a visitor too', async () => {
    server.use(
      http.get(`${PUBLIC_API}/:org/:contest/tasks/:task`, () =>
        HttpResponse.json({
          task: { name: 'sum', label: 'A', title: 'Sum of Two' },
          runs: [],
          shown_inputs: {},
          statement: '![the tree](public/tree.png)\n',
        }),
      ),
    );
    renderApp(PAGE);

    expect(await screen.findByRole('img', { name: 'the tree' })).toHaveAttribute(
      'src',
      '/api/v1/orgs/acme/contests/spring/tasks/sum/public/tree.png',
    );
  });

  it('asks a visitor to sign in for any other task', async () => {
    server.use(
      http.get(`${PUBLIC_API}/:org/:contest/tasks/:task`, () =>
        problem(404, 'not_found'),
      ),
    );
    renderApp(PAGE);

    expect(
      await screen.findByRole('heading', { name: 'Sign in to see this task' }),
    ).toBeVisible();
  });
});
