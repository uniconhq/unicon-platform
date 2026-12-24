import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { delay, http, HttpResponse } from 'msw';
import type { WorkflowForm } from '@/api/schema';
import { TASK_BUILD_CARDS, TASK_SECTIONS } from '@/lib/sections';
import { formatDateTime } from '@/lib/time';
import { comeBackToTab, fakeLiveStream, openStream, realLiveStream } from '@/test/live';
import { renderApp } from '@/test/render';
import { problem, server, signedIn, signedInAs } from '@/test/server';
import { passTime, withFakeTimers } from '@/test/timers';
import {
  CONTEST_API,
  TASK_API,
  draftTask,
  publicationList,
  publishedTask,
  repoFiles,
  standingList,
  taskState,
  published,
} from '@/test/organiser';
import { declared } from '@/test/task-values';
import { nth } from '@/test/nth';

const TASK = '/orgs/acme/contests/spring/tasks/sum';

describe('the task page', () => {
  it('shows the picked toolchain and whether its version was named', async () => {
    server.use(
      signedIn,
      publicationList,
      ...repoFiles,
      http.get(TASK_API, () =>
        HttpResponse.json({
          ...publishedTask,
          toolchains: {
            cpp: { name: 'C++', tool: 'gcc 14.3.0', version: '14' },
            python: { name: 'Python', tool: '3.14.3', version: null },
            kotlin: { name: 'Kotlin', tool: '2.4.0', version: '2.4' },
            csharp: { name: 'C#', tool: '.NET 10.0.1', version: null },
            javascript: { name: 'JavaScript', tool: 'Node.js 26.1.0', version: '26' },
            r: { name: 'R', tool: '4.5.3', version: '4.5' },
          },
        }),
      ),
    );
    renderApp(TASK);
    expect(await screen.findByText('C++: gcc 14.3.0 (named 14)')).toBeInTheDocument();
    expect(
      await screen.findByText('Python: 3.14.3 (newest when first prepared)'),
    ).toBeInTheDocument();
    expect(screen.getByText('Kotlin: 2.4.0 (named 2.4)')).toBeInTheDocument();
    expect(
      screen.getByText('C#: .NET 10.0.1 (newest when first prepared)'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('JavaScript: Node.js 26.1.0 (named 26)'),
    ).toBeInTheDocument();
    expect(screen.getByText('R: 4.5.3 (named 4.5)')).toBeInTheDocument();
  });
  it('says what contestants are graded on, under the task’s name', async () => {
    server.use(signedIn, taskState, publicationList, ...repoFiles);
    renderApp(TASK);

    const status = await screen.findByLabelText('Where the task stands');
    expect(await screen.findByText('Published')).toBeVisible();
    expect(status).toHaveTextContent(
      `Contestants are graded on publication 2, saved ${formatDateTime('2026-09-21T10:00:00Z')}.`,
    );
  });

  it('says where it stands in its contest, which a manager changes on its Settings page', async () => {
    server.use(signedIn, taskState, publicationList, standingList, ...repoFiles);
    const user = userEvent.setup();
    renderApp(TASK);

    const status = await screen.findByLabelText('Where the task stands');
    expect(await within(status).findByText('In Spring:')).toBeVisible();
    expect(within(status).queryByRole('button', { name: /^Change/ })).toBeNull();

    renderApp(`${TASK}/settings`);
    const line = await screen.findByRole('button', {
      name: 'Change B · sum in this contest',
    });
    expect(line).toHaveTextContent('open for the whole contest·Change');
    await user.click(line);
    const dialog = await screen.findByRole('dialog', {
      name: 'B · sum in this contest',
    });
    expect(
      await within(dialog).findByRole('radiogroup', { name: 'Due' }),
    ).toBeVisible();
  });

  it('reads where the task stands in its contest again after a save', async () => {
    let reads = 0;
    server.use(
      http.get(`${CONTEST_API}/organise/tasks`, () => {
        reads += 1;
      }),
      signedIn,
      taskState,
      publicationList,
      standingList,
      ...repoFiles,
      http.post(`${TASK_API}/save`, () =>
        HttpResponse.json(
          published({ grading_changed: true, changes: ['The time limit changes.'] }),
        ),
      ),
    );
    renderApp(`${TASK}?card=statement`);

    const status = await screen.findByLabelText('Where the task stands');
    await within(status).findByText('In Spring:');
    const before = reads;
    fireEvent.change(await screen.findByRole('textbox', { name: 'Statement source' }), {
      target: { value: 'Write the sum of two numbers.\n Now.' },
    });
    await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));

    expect(
      await screen.findByText('Saved and published as publication 3.'),
    ).toBeVisible();
    await waitFor(() => expect(reads).toBeGreaterThan(before));
  });

  it('goes back to the contest once the task is removed from its Settings page, reading the task no more', async () => {
    const afterRemoval: string[] = [];
    let removed = false;
    server.use(
      // The contest page reads each task's request and tree, and this one
      // is still in the contest these handlers serve.
      http.get(`${TASK_API}*`, ({ request }) => {
        const path = new URL(request.url).pathname;
        const ofContest = ['/request', '/tree'].some((end) => path.endsWith(end));
        if (removed && !ofContest) afterRemoval.push(path);
      }),
      signedIn,
      taskState,
      publicationList,
      standingList,
      ...repoFiles,
      http.post(`${TASK_API}/take-out`, () => {
        removed = true;
        return HttpResponse.json({ done: 'remove' });
      }),
    );
    const user = userEvent.setup();
    renderApp(`${TASK}/settings`);

    await user.click(
      await screen.findByRole('button', {
        name: 'Change B · sum in this contest',
      }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'B · sum in this contest',
    });
    await user.click(
      within(dialog).getByRole('button', { name: 'Remove B · sum from the contest' }),
    );
    const asked = await screen.findByRole('dialog', {
      name: 'Remove B · sum from the contest?',
    });
    await user.click(within(asked).getByRole('button', { name: 'Remove it' }));

    expect(
      await screen.findByRole('heading', { name: 'spring', level: 1 }),
    ).toBeVisible();
    expect(afterRemoval).toEqual([]);
  });

  it('says where it stands in its contest as text to an observer of the contest', async () => {
    server.use(
      ...signedInAs('observer', { task: publishedTask }),
      taskState,
      publicationList,
      standingList,
      ...repoFiles,
    );
    renderApp(TASK);

    const status = await screen.findByLabelText('Where the task stands');
    expect(await within(status).findByText('open for the whole contest')).toBeVisible();
    expect(
      within(status).queryByRole('button', { name: /in this contest$/ }),
    ).toBeNull();
  });

  it('lists what kept the last save from publishing, each where it is', async () => {
    server.use(
      signedIn,
      publicationList,
      ...repoFiles,
      http.get(TASK_API, () => HttpResponse.json(draftTask)),
    );
    renderApp(TASK);

    const status = await screen.findByLabelText('Where the task stands');
    expect(await screen.findByText('Last save has problems')).toBeVisible();
    expect(status).toHaveTextContent(
      'The last save has problems, so it was kept as a draft and contestants are graded as before.',
    );
    const errors = within(status).getByRole('list', { name: 'Errors' });
    expect(within(errors).getByRole('listitem')).toHaveTextContent(
      'Inputs: setter: There is no file under data/hidden/ in the task.',
    );
  });

  it('says so when nothing is published yet, and when a save was kept back', async () => {
    server.use(
      signedIn,
      ...repoFiles,
      http.get(TASK_API, () =>
        HttpResponse.json({ ...publishedTask, latest: null, draft: true }),
      ),
      http.get(`${TASK_API}/publications`, () => HttpResponse.json([])),
    );
    renderApp(TASK);

    const status = await screen.findByLabelText('Where the task stands');
    expect(status).toHaveTextContent(
      'Not published yet, so contestants cannot be graded on it.',
    );
    expect(
      await within(status).findByText(
        'The task is saved and has no problems, but it is not published yet.',
      ),
    ).toBeVisible();
  });

  it('shows a skeleton while where it stands loads', async () => {
    server.use(
      signedIn,
      ...repoFiles,
      http.get(TASK_API, async () => {
        await delay('infinite');
        return HttpResponse.json({});
      }),
    );
    renderApp(TASK);

    await screen.findByRole('heading', { name: 'sum', level: 1 });
    expect(screen.getAllByRole('status', { name: 'Loading' }).length).toBeGreaterThan(
      1,
    );
  });

  it('shows the refusal, and tries again on request', async () => {
    let refused = true;
    server.use(
      signedIn,
      publicationList,
      ...repoFiles,
      http.get(TASK_API, () =>
        refused ? problem(404, 'not_found') : HttpResponse.json(publishedTask),
      ),
    );
    renderApp(TASK);

    expect((await screen.findAllByText('not_found detail'))[0]).toBeVisible();
    refused = false;
    await userEvent.click(nth(screen.getAllByRole('button', { name: 'Try again' }), 0));
    expect(await screen.findByLabelText('Where the task stands')).toHaveTextContent(
      'Contestants are graded on publication 2',
    );
  });

  it('builds the task in order with cards, each leading to where its part is done', async () => {
    server.use(
      signedIn,
      taskState,
      publicationList,
      ...repoFiles,
      // A saved workflow that reads, so the Scoring and Checks cards are there.
      http.get(`${TASK_API}/workflow-form`, () =>
        HttpResponse.json({
          workflow: 'unicon/classic@v6',
          newer: null,
          problem: null,
          inputs: [],
          yanked: null,
          text_values: [],
          value_words: {},
          limits: { max: 50, count: 1, per: 30 },
        } satisfies WorkflowForm),
      ),
    );
    renderApp(TASK);

    await screen.findByRole('region', { name: 'Workflow' });
    const cards = TASK_BUILD_CARDS.map((card) =>
      screen.getByRole('region', { name: card.label }),
    );
    for (const [at, card] of cards.entries()) {
      const next = cards[at + 1];
      if (next !== undefined) {
        expect(card.compareDocumentPosition(next)).toBe(
          Node.DOCUMENT_POSITION_FOLLOWING,
        );
      }
    }
    expect(
      await within(screen.getByRole('region', { name: 'Statement' })).findByRole(
        'textbox',
        { name: 'Statement source' },
      ),
    ).toHaveValue('Write the sum of two numbers.\n');
    expect(
      within(screen.getByRole('region', { name: 'Workflow' })).getByRole('button', {
        name: 'Choose a workflow',
      }),
    ).toBeVisible();
  });

  it('counts every grading of the task, not one page of them', async () => {
    server.use(
      signedIn,
      taskState,
      publicationList,
      ...repoFiles,
      http.get(`${TASK_API}/gradings/queue`, () =>
        HttpResponse.json({ queued: 2, dispatched: 1, failed: 0, total: 640 }),
      ),
    );
    renderApp(TASK);
    const gradings = await screen.findByRole('region', { name: 'Gradings' });
    expect(
      await within(gradings).findByText('640 gradings, 3 waiting to be graded.'),
    ).toBeVisible();
  });

  it('counts submissions still missing a mark, rather than contestant rows', async () => {
    const submission = (number: number, mark: string | null) => ({
      number,
      counted_by: [{ leaderboard: 'grades', column: 'points' }],
      marks: [{ value: 'score', mark }],
    });
    server.use(
      signedIn,
      taskState,
      publicationList,
      ...repoFiles,
      http.get(`${TASK_API}/organise/queue`, () =>
        HttpResponse.json([
          {
            closed_at: '2026-10-01T12:00:00Z',
            contestant: { id: 'ada', name: 'Ada' },
            submissions: [
              submission(1, null),
              submission(2, null),
              submission(3, '10'),
            ],
          },
        ]),
      ),
    );
    renderApp(TASK);
    const marking = await screen.findByRole('region', { name: 'Marking' });
    expect(
      await within(marking).findByText('2 submissions waiting for marks'),
    ).toBeVisible();
  });

  it('gives each section a card, in the order of its sections', async () => {
    server.use(signedIn, taskState, publicationList, ...repoFiles);
    renderApp(TASK);

    const running = await screen.findByRole('group', { name: 'Running the task' });
    expect(
      within(running)
        .getAllByRole('heading', { level: 2 })
        .map((heading) => within(heading).getByRole('link').getAttribute('href')),
    ).toEqual(
      TASK_SECTIONS.filter((section) => section.card === 'grid').map(
        (section) => `${TASK}/${section.segment}`,
      ),
    );
    expect(
      within(await screen.findByRole('region', { name: 'Settings' })).getByRole(
        'link',
        {
          name: 'Settings',
        },
      ),
    ).toHaveAttribute('href', `${TASK}/settings`);
    expect(
      await within(screen.getByRole('region', { name: 'Publications' })).findByText(
        /^Contestants are graded on publication 2/,
      ),
    ).toBeVisible();
  });
});

describe('a task opened after a save whose packages are prepared', () => {
  withFakeTimers();

  const PREPARING = {
    id: 'one',
    status: 'preparing',
    reason: null,
    errors: [],
    result: null,
  };

  function draftOf(preparation: () => object) {
    let state = { ...publishedTask, draft: true };
    let asked = 0;
    server.use(
      signedIn,
      publicationList,
      ...repoFiles,
      http.get(TASK_API, () => HttpResponse.json(state)),
      http.get(`${TASK_API}/preparation`, () => {
        asked += 1;
        return HttpResponse.json(preparation());
      }),
    );
    return {
      asked: () => asked,
      publish: () => {
        state = publishedTask;
      },
    };
  }

  it('says they are being prepared, and that it is published once they are ready', async () => {
    let preparation: object = PREPARING;
    const { publish, asked } = draftOf(() => preparation);
    renderApp(TASK);

    const status = await screen.findByLabelText('Where the task stands');
    expect(
      await within(status).findByText(/^The last save’s packages are being prepared/),
    ).toBeVisible();
    expect(screen.getByText('Preparing')).toBeVisible();
    expect(within(status).queryByRole('button', { name: 'Publish it' })).toBeNull();

    preparation = { ...PREPARING, status: 'ready', result: published() };
    publish();
    await passTime(3_000);
    expect(await screen.findByText('Published')).toBeVisible();
    expect(status).not.toHaveTextContent('packages');
    const before = asked();
    await passTime(10_000);
    expect(asked()).toBe(before);
  });

  it('says why they could not be prepared', async () => {
    draftOf(() => ({
      ...PREPARING,
      status: 'refused',
      reason: 'No Python 3.14 wheel for old-package',
    }));
    renderApp(TASK);

    const status = await screen.findByLabelText('Where the task stands');
    expect(
      await within(status).findByText(/No Python 3.14 wheel for old-package/),
    ).toBeVisible();
    expect(within(status).getByRole('button', { name: 'Publish it' })).toBeVisible();
  });

  it('leads from each package that could not be prepared to its field', async () => {
    draftOf(() => ({
      ...PREPARING,
      status: 'refused',
      reason: 'No wheel for old-package',
      errors: [
        {
          path: ['environment', 'python', 'packages', 0],
          message: 'No wheel for old-package',
        },
      ],
    }));
    renderApp(TASK);

    const status = await screen.findByLabelText('Where the task stands');
    expect(
      await within(status).findByRole('link', { name: 'Toolchains: python' }),
    ).toHaveAttribute('href', `${TASK}?card=environment&field=toolchain-python`);
  });
});

describe('what the task has, under its name', { timeout: 20_000 }, () => {
  /** The sum task with a statement, on the classic workflow. */
  function readyBackend(state = publishedTask) {
    const saves: unknown[] = [];
    server.use(
      signedIn,
      publicationList,
      http.get(TASK_API, () => HttpResponse.json(state)),
      http.get(`${TASK_API}/history`, () =>
        HttpResponse.json([
          {
            version: '2b3c4d5e6f7a8b9c0d1e',
            at: '2026-09-21T10:00:00Z',
            author: 'alice',
            author_id: 3,
            message: 'Save the task',
          },
        ]),
      ),
      http.get(`${TASK_API}/workflow-form`, () =>
        HttpResponse.json({
          workflow: 'unicon/classic@v6',
          newer: null,
          problem: null,
          inputs: [
            declared('time_limit', 'number', { title: 'Time limit', unit: 'seconds' }),
          ],
        }),
      ),
      http.post(`${TASK_API}/save`, async ({ request }) => {
        saves.push(await request.json());
        return HttpResponse.json(published());
      }),
      ...repoFiles,
    );
    return { saves };
  }

  it('lists only what the server says the task lacks, each going to where it is fixed', async () => {
    readyBackend({
      ...publishedTask,
      draft: true,
      missing: [
        { part: 'inputs', text: 'Time limit needs a value.' },
        { part: 'scoring', text: 'The total needs a formula.' },
      ],
    });
    renderApp(TASK);

    const row = await screen.findByRole('list', { name: 'Before it is ready' });
    const items = within(row)
      .getAllByRole('listitem')
      .map((item) => [
        within(item).getByRole('img').getAttribute('aria-label'),
        item.textContent.slice(1),
      ]);
    expect(items).toEqual([
      ['To do', 'Time limit needs a value.'],
      ['To do', 'The total needs a formula.'],
    ]);
    expect(
      within(row).getByRole('link', { name: 'Time limit needs a value.' }),
    ).toHaveAttribute('href', `${TASK}?card=inputs`);
    expect(
      within(row).getByRole('link', { name: 'The total needs a formula.' }),
    ).toHaveAttribute('href', `${TASK}?card=scoring`);
  });

  it('does not tick a statement the server says is not written yet', async () => {
    readyBackend({
      ...publishedTask,
      head_statement_written: false,
      missing: [{ part: 'statement', text: 'The statement is not written yet.' }],
    });
    renderApp(TASK);

    const row = await screen.findByRole('list', { name: 'Before it is ready' });
    const first = nth(within(row).getAllByRole('listitem'), 0);
    expect(first).toHaveTextContent('The statement is not written yet.');
    expect(within(first).getByRole('img')).toHaveAttribute('aria-label', 'To do');
  });

  it('says nothing is missing when the server names nothing the task lacks', async () => {
    readyBackend({ ...publishedTask, missing: [] });
    renderApp(TASK);

    const standing = await screen.findByLabelText('Where the task stands');
    expect(standing).toHaveTextContent('Nothing is missing.');
    expect(
      within(standing).queryByRole('list', { name: 'Before it is ready' }),
    ).toBeNull();
    expect(within(standing).queryByText('Runs')).toBeNull();
  });

  it('says who saved the publication contestants are graded on', async () => {
    readyBackend();
    renderApp(TASK);

    expect(await screen.findByLabelText('Where the task stands')).toHaveTextContent(
      `Contestants are graded on publication 2, saved ${formatDateTime('2026-09-21T10:00:00Z')} by alice.`,
    );
  });

  it('publishes a draft kept back, as it is, when asked', async () => {
    const { saves } = readyBackend({ ...publishedTask, draft: true });
    renderApp(TASK);

    const status = await screen.findByLabelText('Where the task stands');
    expect(
      await within(status).findByText(
        'The last save was kept as a draft, so contestants are graded as before.',
      ),
    ).toBeVisible();
    await userEvent.click(within(status).getByRole('button', { name: 'Publish it' }));

    expect(
      await screen.findByText('Saved and published as publication 3.'),
    ).toBeVisible();
    expect(saves).toEqual([{ changes: [], confirm: false, keep_as_draft: false }]);
  });
});

describe('releasing results', () => {
  it('asks first and then shows who released them', async () => {
    const user = userEvent.setup();
    let confirmed = false;
    server.use(
      signedIn,
      publicationList,
      ...repoFiles,
      http.get(TASK_API, () =>
        HttpResponse.json({
          ...publishedTask,
          results: confirmed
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
            : { released: false, history: [] },
        }),
      ),
      http.post(`${TASK_API}/results/release`, async ({ request }) => {
        const body = (await request.json()) as { confirm: boolean };
        if (!body.confirm) {
          return problem(409, 'confirmation_required', {
            detail: 'Score becomes visible to contestants.',
          });
        }
        confirmed = true;
        return HttpResponse.json({
          released: true,
          history: [
            { action: 'released', at: '2026-10-25T01:00:00Z', by: 7, by_name: 'kenny' },
          ],
        });
      }),
    );
    renderApp(`${TASK}/settings`);
    await user.click(await screen.findByRole('button', { name: 'Release results' }));
    expect(
      await screen.findByText('Score becomes visible to contestants.'),
    ).toBeVisible();
    const dialog = screen.getByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Release results' }));
    expect(
      await screen.findByRole('list', { name: 'Results history' }),
    ).toHaveTextContent('Released by kenny');
  });

  it('reads the task again after a release, rather than keeping what the release answered', async () => {
    let released = false;
    const history = [
      { action: 'released', at: '2026-10-25T01:00:00Z', by: 7, by_name: 'kenny' },
    ];
    server.use(
      signedIn,
      publicationList,
      ...repoFiles,
      http.get(TASK_API, () =>
        HttpResponse.json({
          ...publishedTask,
          // By the time the task is read again, ana has taken them back.
          results: released
            ? {
                released: false,
                history: [
                  ...history,
                  {
                    action: 'hidden_again',
                    at: '2026-10-25T01:05:00Z',
                    by: 8,
                    by_name: 'ana',
                  },
                ],
              }
            : { released: false, history: [] },
        }),
      ),
      http.post(`${TASK_API}/results/release`, () => {
        released = true;
        return HttpResponse.json({ released: true, history });
      }),
    );
    const user = userEvent.setup();
    renderApp(`${TASK}/settings`);
    await user.click(await screen.findByRole('button', { name: 'Release results' }));
    expect(
      await screen.findByRole('list', { name: 'Results history' }),
    ).toHaveTextContent('Taken back by ana');
    expect(screen.getByText('Results are not released.')).toBeVisible();
  });

  /** A task whose release and take-back ask first; each one confirmed gets `answer`. */
  function askedFirst(
    released: boolean,
    answer: () => Response = () => HttpResponse.json({ released, history: [] }),
  ) {
    const task = { released };
    const confirmed: string[] = [];
    server.use(
      signedIn,
      publicationList,
      ...repoFiles,
      http.get(TASK_API, () =>
        HttpResponse.json({
          ...publishedTask,
          results: { released: task.released, history: [] },
        }),
      ),
      http.post(`${TASK_API}/results/:action`, async ({ request, params }) => {
        const { confirm } = (await request.json()) as { confirm: boolean };
        if (!confirm)
          return problem(409, 'confirmation_required', {
            detail: 'Score changes for contestants.',
          });
        confirmed.push(String(params.action));
        return answer();
      }),
    );
    return { task, confirmed };
  }

  it('takes released results back', async () => {
    const user = userEvent.setup();
    const { confirmed } = askedFirst(true);
    renderApp(`${TASK}/settings`);
    await user.click(await screen.findByRole('button', { name: 'Take back' }));
    const dialog = await screen.findByRole('dialog', { name: 'Take back' });
    await user.click(within(dialog).getByRole('button', { name: 'Take back' }));
    await waitFor(() => expect(confirmed).toEqual(['hide']));
  });

  it('says in the question that a release did not go through', async () => {
    const user = userEvent.setup();
    askedFirst(false, () => problem(503, 'unavailable'));
    renderApp(`${TASK}/settings`);
    await user.click(await screen.findByRole('button', { name: 'Release results' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Release results' }));
    expect(
      await within(dialog).findByText('Couldn’t change the release'),
    ).toBeVisible();
    expect(screen.getAllByText('Couldn’t change the release')).toHaveLength(1);
  });

  it('gives no button to an organiser who is no manager', async () => {
    server.use(
      ...signedInAs('observer', { task: publishedTask }),
      publicationList,
      ...repoFiles,
    );
    renderApp(`${TASK}/settings`);
    expect(await screen.findByText('Results are not released.')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Release results' })).toBeNull();
  });

  describe('while someone else does too', () => {
    beforeEach(fakeLiveStream);
    afterEach(realLiveStream);

    it('releases what it asked to release, never takes it back', async () => {
      const user = userEvent.setup();
      const { task, confirmed } = askedFirst(false);
      renderApp(`${TASK}/settings`);
      await user.click(await screen.findByRole('button', { name: 'Release results' }));
      const dialog = await screen.findByRole('dialog', { name: 'Release results' });

      task.released = true;
      openStream();
      comeBackToTab();
      expect(await screen.findByText('Results are released.')).toBeInTheDocument();

      await user.click(within(dialog).getByRole('button', { name: 'Release results' }));
      await waitFor(() => expect(confirmed).toEqual(['release']));
    });
  });
});

describe("the task's publications", () => {
  it('lists them newest first, with whether and how each changed grading', async () => {
    server.use(signedIn, taskState, publicationList, ...repoFiles);
    renderApp(`${TASK}/publications`);

    const list = await screen.findByRole('list', { name: 'Publications' });
    const [newest, oldest] = Array.from(list.children);
    expect(newest).toHaveTextContent('Publication 2');
    expect(newest).toHaveTextContent('grades the same as the one before');
    expect(oldest).toHaveTextContent('Publication 1');
    expect(oldest).toHaveTextContent('changed how submissions are graded');
    expect(within(list).getByText('grade.yml added')).toBeVisible();
  });

  it('restores a publication the task is not at as a new save, asked first', async () => {
    const sent: unknown[] = [];
    server.use(
      signedIn,
      taskState,
      publicationList,
      ...repoFiles,
      http.post(`${TASK_API}/restore`, async ({ request }) => {
        const body = (await request.json()) as { confirm: boolean };
        sent.push(body);
        return body.confirm
          ? HttpResponse.json({ version: '4d5e', errors: [], held_back: [] })
          : problem(409, 'confirmation_required', {
              detail: 'The contest is running. Publish this change now?',
              changes: [],
              asked: '2b3c:2',
            });
      }),
    );
    const user = userEvent.setup();
    renderApp(`${TASK}/publications`);

    const list = await screen.findByRole('list', { name: 'Publications' });
    // The task is at publication 2, so only publication 1 is offered.
    expect(
      await within(list).findByRole('button', { name: 'Restore publication 1' }),
    ).toBeVisible();
    expect(
      within(list).queryByRole('button', { name: 'Restore publication 2' }),
    ).toBeNull();
    await user.click(
      within(list).getByRole('button', { name: 'Restore publication 1' }),
    );
    expect(
      await within(list).findByRole('button', { name: 'Keep as draft' }),
    ).toBeVisible();
    await user.click(
      await within(list).findByRole('button', { name: 'Publish the change' }),
    );

    expect(await within(list).findByRole('status')).toHaveTextContent(
      'Saved as a draft.',
    );
    expect(sent).toEqual([
      { version: '1a2b3c4d5e6f7a8b9c0d', confirm: false, keep_as_draft: false },
      {
        version: '1a2b3c4d5e6f7a8b9c0d',
        confirm: true,
        asked: '2b3c:2',
        keep_as_draft: false,
      },
    ]);
  });

  it('says so when there are none yet', async () => {
    server.use(
      signedIn,
      taskState,
      http.get(`${TASK_API}/publications`, () => HttpResponse.json([])),
    );
    renderApp(`${TASK}/publications`);

    expect(
      await screen.findByText(
        'None yet. The first save without problems publishes the task.',
      ),
    ).toBeVisible();
  });
});
