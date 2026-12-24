import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { delay, http, HttpResponse } from 'msw';
import type {
  RegradeSummary,
  SaveRequest,
  TaskStanding,
  UnlistedTask,
} from '@/api/schema';
import { isoOf, localOf } from '../shared/times';
import { CONTEST_SECTIONS } from '@/lib/sections';
import { formatDateTime } from '@/lib/time';
import { home } from '@/test/contestant';
import { taskMay } from '@/test/may';
import { expectAskedToLeave, expectLeavesAtOnce } from '@/test/leave';
import { renderApp } from '@/test/render';
import { comeBackToTab, fakeLiveStream, openStream, realLiveStream } from '@/test/live';
import { afterAnswers, problem, server, signedIn, signedInAs } from '@/test/server';
import {
  CONTEST_API,
  contestSettings,
  onlyAtSum,
  onlyAtSpring,
  contestValues,
  repoFiles,
  settingsOf,
  taskRequestOf,
  standingList,
  standings,
  taskList,
  published,
} from '@/test/organiser';
import { passTime, withFakeTimers } from '@/test/timers';
import { workflowItem } from '@/test/workflows';

const CONTEST = '/orgs/acme/contests/spring';

describe("the contest page's header", () => {
  it('names the contest, says where it stands, and leads to the page its contestants see', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    renderApp(CONTEST);

    const title = await screen.findByRole('heading', { name: 'spring', level: 1 });
    expect(title).toBeVisible();
    const header = title.closest('header');
    if (header === null) throw new Error('the title is in a header');
    expect(
      await within(header).findByRole('timer', { name: 'Contest status' }),
    ).toHaveTextContent(/^Draft$/);
    expect(screen.getByRole('link', { name: 'View as a contestant' })).toHaveAttribute(
      'href',
      '/contests/acme/spring',
    );
    expect(screen.queryByRole('timer', { name: 'Contest countdown' })).toBeNull();
  });

  // The server's clock reads 2026-09-12T10:00:00Z.
  it.each([
    ['a draft', { state: 'draft' }, 'Draft'],
    [
      'a contest yet to start',
      { start: '2026-09-14T14:30:00Z', end: '2026-09-20T00:00:00Z' },
      `Starts ${formatDateTime('2026-09-14T14:30:00Z')} · in 2d 4h`,
    ],
    [
      'a live contest',
      { start: '2026-09-01T00:00:00Z', end: '2026-09-26T07:30:00Z' },
      `Live · ends ${formatDateTime('2026-09-26T07:30:00Z')} · in 13d 21h`,
    ],
    [
      'an ended contest',
      { start: '2026-09-01T00:00:00Z', end: '2026-09-10T00:00:00Z' },
      `Ended ${formatDateTime('2026-09-10T00:00:00Z')}`,
    ],
  ] as const)('says where %s stands in one badge', async (_, dates, text) => {
    server.use(
      signedIn,
      standingList,
      ...repoFiles,
      http.get(`${CONTEST_API}/home`, () =>
        HttpResponse.json(home({ state: 'published', ...dates })),
      ),
    );
    renderApp(CONTEST);

    const badge = await screen.findByRole('timer', { name: 'Contest status' });
    await waitFor(() => expect(badge.textContent).toBe(text));
  });
});

describe("the contest's settings at a glance", () => {
  it('says its schedule, how people enter and in teams or not, and who sees it once, on its status', async () => {
    server.use(
      signedIn,
      standingList,
      http.get(`${CONTEST_API}/settings`, () =>
        HttpResponse.json(
          settingsOf({
            name: 'Spring',
            start: '2026-10-01T09:00:00Z',
            end: '2026-10-01T14:00:00Z',
            state: 'draft',
            visibility: 'everyone',
            registration: {
              capacity: 500,
              ways: [
                { invite: {} },
                { signup: { domains: ['u.nus.edu'], approval: 'auto' } },
              ],
            },
            contestants: { most: 3, fewest: 2 },
          }),
        ),
      ),
      ...repoFiles,
    );
    renderApp(CONTEST);

    const summary = await screen.findByLabelText('The settings');
    const values = within(summary)
      .getAllByRole('definition')
      .map((value) => value.textContent);
    expect(
      within(summary)
        .getAllByRole('term')
        .map((term) => term.textContent),
    ).toEqual(['Schedule', 'How people enter', 'Teams', 'Who sees it']);
    expect(values).toEqual([
      `${formatDateTime('2026-10-01T09:00:00Z')} to ${formatDateTime('2026-10-01T14:00:00Z')}`,
      'Anyone you invite, or anyone with an @u.nus.edu email can register from when the contest opens until the contest ends. Each is approved straight away. At most 500 contestants can register.',
      'Teams of 2 to 3 people, fixed when the contest starts',
      'Anyone, signed in or not',
    ]);
    expect(screen.getAllByText(/Who sees it/)).toHaveLength(1);
    const card = screen.getByRole('region', { name: 'Settings' });
    expect(within(card).getByRole('link', { name: 'Settings' })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/settings',
    );
  });
});

describe("the contest's regrades", () => {
  it('sums up a task’s latest regrade on the contest page, each count a link to those submissions on Gradings', async () => {
    const regrade: RegradeSummary = {
      id: '0199a2c1-0000-7000-8000-0000000000bb',
      task: 'sum',
      label: 'B',
      cause: 'rejudge',
      publication: 3,
      started_at: '2026-10-12T14:00:00Z',
      started_by: 7,
      started_by_name: 'alice',
      total: 12,
      graded: 12,
      running: false,
      counts: {
        regraded: 9,
        new: 3,
        running: 0,
        failed: 0,
        over_limit: 0,
      },
      may_manage: true,
    };
    server.use(
      signedIn,
      standingList,
      ...repoFiles,
      http.get(`${CONTEST_API}/gradings/regrades`, () => HttpResponse.json([regrade])),
    );
    renderApp(CONTEST);

    const regrades = await screen.findByRole('region', { name: 'Regrades' });
    const summary = within(regrades).getByRole('listitem', { name: 'Regrade of B' });
    expect(summary).toHaveTextContent(
      'Regrade of B: 12 graded · 3 graded for the first time',
    );
    const gradings = `${CONTEST}/gradings`;
    expect(
      within(summary).getByRole('link', { name: '3 graded for the first time' }),
    ).toHaveAttribute('href', `${gradings}?regrade=${regrade.id}&change=new`);
    expect(within(summary).getByRole('link', { name: '12 graded' })).toHaveAttribute(
      'href',
      `${gradings}?regrade=${regrade.id}`,
    );
  });
});

describe("the contest's tasks", () => {
  it('lists the tasks in order, each by its letter and name, linking to its page', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    renderApp(CONTEST);

    const list = await screen.findByRole('list', { name: 'Tasks' });
    expect([...list.children].map((item) => item.getAttribute('aria-label'))).toEqual([
      'A · sort',
      'B · sum',
    ]);
    expect(
      within(list)
        .getAllByRole('link')
        .map((link) => [link.textContent, link.getAttribute('href')]),
    ).toEqual([
      ['A · sort', '/orgs/acme/contests/spring/tasks/sort'],
      ['B · sum', '/orgs/acme/contests/spring/tasks/sum'],
    ]);
  });

  it('calls each task by its letter and its title, as its settings give it', async () => {
    server.use(
      signedIn,
      standingList,
      http.get(`${CONTEST_API}/tasks/:task/request`, ({ params }) =>
        HttpResponse.json(
          taskRequestOf({ name: params['task'] === 'sort' ? 'Sorting' : 'Sum of two' }),
        ),
      ),
      ...repoFiles,
    );
    renderApp(CONTEST);

    const list = await screen.findByRole('list', { name: 'Tasks' });
    await waitFor(() =>
      expect(
        within(list)
          .getAllByRole('link')
          .map((link) => [link.textContent, link.getAttribute('href')]),
      ).toEqual([
        ['A · Sorting', '/orgs/acme/contests/spring/tasks/sort'],
        ['B · Sum of two', '/orgs/acme/contests/spring/tasks/sum'],
      ]),
    );
  });

  it("says each task's latest publication and its timeline as one line, defaults resolved", async () => {
    server.use(signedIn, standingList, ...repoFiles);
    renderApp(CONTEST);

    const sort = await screen.findByRole('listitem', { name: 'A · sort' });
    // The first publication has none before it to have changed from.
    expect(sort).toHaveTextContent(
      `Publication 1, ${formatDateTime('2026-09-20T10:00:00Z')}`,
    );
    expect(sort).not.toHaveTextContent(/grades|grading/);
    expect(sort).toHaveTextContent(
      `open for the whole contest; due ${formatDateTime('2026-10-08T09:00:00Z')}`,
    );

    const sum = screen.getByRole('listitem', { name: 'B · sum' });
    expect(sum).toHaveTextContent('open for the whole contest');
  });

  it('names a time of its own, and the marks the server says each contestant may make', async () => {
    const [sort] = standings;
    if (sort === undefined) throw new Error('standings has sort');
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/organise/tasks`, () =>
        HttpResponse.json([
          {
            ...sort,
            marks: 2,
            timeline: {
              ...sort.timeline,
              release_at: '2026-10-02T09:00:00Z',
            },
          },
        ]),
      ),
      http.get(`${CONTEST_API}/settings`, () =>
        HttpResponse.json(
          settingsOf({
            name: 'Spring',
            start: '2026-10-01T09:00:00Z',
            end: '2026-10-15T09:00:00Z',
            state: 'draft',
            visibility: 'signed-in',
            tasks: [{ id: 'sort' }],
          }),
        ),
      ),
      ...repoFiles,
    );
    renderApp(CONTEST);

    expect(await screen.findByRole('listitem', { name: 'A · sort' })).toHaveTextContent(
      `opens ${formatDateTime('2026-10-02T09:00:00Z')}; due ${formatDateTime('2026-10-08T09:00:00Z')}; closes with the contest; a contestant may mark up to 2 submissions`,
    );
  });

  it("says how many problems hold back a task's last save, which its own page lists", async () => {
    server.use(signedIn, standingList, ...repoFiles);
    renderApp(CONTEST);

    const sum = await screen.findByRole('listitem', { name: 'B · sum' });
    expect(sum).toHaveTextContent(
      `Publication 2, ${formatDateTime('2026-09-21T10:00:00Z')}`,
    );
    expect(sum).not.toHaveTextContent(/unchanged|how it grades/);
    expect(sum).toHaveTextContent('1 problem in its last save');
    expect(within(sum).queryByRole('list', { name: 'Errors' })).toBeNull();
  });

  it('says a task that has never published so, and its timeline', async () => {
    const fresh: TaskStanding = {
      task: { name: 'max' },
      label: 'C',
      withdrawn: false,
      submissions: 0,
      take_out: 'remove',
      marks: null,
      state: {
        head: 'a1',
        latest: null,
        draft: true,
        errors: [{ path: [], message: 'task.yaml is missing.' }],
        statement_written: false,
        head_statement_written: false,
        missing: [],
        toolchains: {},
        results: { history: [], released: false },
        may: taskMay('admin'),
      },
      timeline: {
        release_at: '2026-10-01T09:00:00Z',
        due: null,
        closes: '2026-10-15T09:00:00Z',
      },
    };
    server.use(
      signedIn,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, () =>
        HttpResponse.json([
          fresh,
          {
            ...fresh,
            task: { name: 'min' },
            label: 'D',
            state: { ...fresh.state, errors: [] },
          },
        ]),
      ),
    );
    renderApp(CONTEST);

    const max = await screen.findByRole('listitem', { name: 'C · max' });
    expect(max).toHaveTextContent('Never published');
    expect(max).toHaveTextContent('1 problem in its last save');
    expect(max).toHaveTextContent('open for the whole contest');

    const min = screen.getByRole('listitem', { name: 'D · min' });
    expect(min).toHaveTextContent('Never published');
    expect(min).toHaveTextContent('Draft, not published');
  });

  it("reads the tasks afresh on coming back from saving the contest's settings", async () => {
    // The tasks as read once the save is in, which the contest's page must show.
    let readsAfterSave = 0;
    let saved = false;
    server.use(
      signedIn,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, () => {
        if (saved) readsAfterSave += 1;
        return HttpResponse.json(standings);
      }),
      http.put(`${CONTEST_API}/settings`, () => {
        saved = true;
        return HttpResponse.json({ version: '9f8e7d6c5b4a39281706', notes: [] });
      }),
    );
    renderApp(`${CONTEST}/settings`);

    const form = await screen.findByRole('form', { name: 'Contest settings' });
    await userEvent.type(
      within(form).getByRole('textbox', { name: 'Description' }),
      'Ours',
    );
    await userEvent.click(within(form).getByRole('button', { name: 'Save settings' }));
    await screen.findByText('Saved.');

    const trail = screen.getByRole('navigation', { name: 'Breadcrumb' });
    await userEvent.click(within(trail).getByRole('link', { name: 'spring' }));
    await screen.findByRole('list', { name: 'Tasks' });
    expect(readsAfterSave).toBeGreaterThan(0);
  });

  it('shows a skeleton while the tasks load', async () => {
    server.use(
      signedIn,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, async () => {
        await delay('infinite');
        return HttpResponse.json([]);
      }),
    );
    renderApp(CONTEST);

    const tasks = await screen.findByRole('region', { name: 'Tasks' });
    expect(within(tasks).getByRole('status', { name: 'Loading' })).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Tasks' })).not.toBeInTheDocument();
  });

  it('shows the refusal when the tasks may not be listed, and keeps the rest of the page', async () => {
    server.use(
      signedIn,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, () =>
        problem(403, 'forbidden', {
          detail: 'You need the observer role at acme/spring.',
        }),
      ),
    );
    renderApp(CONTEST);

    expect(
      await screen.findByText('You need the observer role at acme/spring.'),
    ).toBeVisible();
    const cards = screen.getByRole('group', { name: "The contest's sections" });
    expect(
      within(cards).getByRole('link', { name: 'Contest organisers' }),
    ).toBeVisible();
    expect(await within(cards).findByText('0 organisers')).toBeVisible();
  });

  it("shows the settings' errors at their paths and lists the tasks by name when the settings cannot be read", async () => {
    server.use(
      signedIn,
      ...repoFiles,
      taskList,
      // As the backend answers Unicon's `InvalidDefinition` naming contest.yaml.
      http.get(`${CONTEST_API}/organise/tasks`, () =>
        problem(422, 'invalid_definition', {
          title: 'Unprocessable Content',
          detail:
            'contest.yaml has 2 problems; the first is at tasks[0].due: It is not a time with an offset.',
          errors: [
            { path: ['tasks', 0, 'due'], message: 'It is not a time with an offset.' },
            { path: [], message: 'end comes before start.' },
          ],
        }),
      ),
    );
    renderApp(CONTEST);

    const tasks = await screen.findByRole('region', { name: 'Tasks' });
    const alert = await within(tasks).findByRole('alert');
    expect(alert).toHaveTextContent("The contest's settings cannot be read");
    expect(alert).toHaveTextContent(
      'Fix each problem where it is listed, or fix them as text in the stored settings.',
    );
    expect(
      within(alert).getByRole('link', { name: 'the stored settings' }),
    ).toHaveAttribute('href', '/orgs/acme/contests/spring/settings#file');
    const errors = within(alert).getByRole('list', { name: 'Errors' });
    expect(
      within(errors)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual([
      'Tasks, A: Due: It is not a time with an offset.',
      'Settings: end comes before start.',
    ]);
    expect(within(errors).getByRole('link', { name: 'Tasks, A: Due' })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring?part=tasks&field=due&item=0',
    );
    const list = await screen.findByRole('list', { name: 'Tasks' });
    expect(within(list).getByRole('link', { name: 'sum' })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/tasks/sum',
    );
    expect(screen.getByRole('button', { name: 'New task' })).toBeVisible();
  });

  it('leads someone with a role only at a task to it, each list holding what they hold a role in', async () => {
    server.use(...onlyAtSum, ...repoFiles);
    const user = userEvent.setup();
    renderApp('/orgs/acme');

    const contests = await screen.findByRole('list', { name: 'Contests' });
    expect(screen.queryByRole('alert')).toBeNull();
    await user.click(await within(contests).findByRole('link', { name: 'spring' }));

    const own = await screen.findByRole('list', { name: 'Tasks' });
    await waitFor(() =>
      expect(
        within(own)
          .getAllByRole('link')
          .map((link) => [link.textContent, link.getAttribute('href')]),
      ).toEqual([['B · sum', '/orgs/acme/contests/spring/tasks/sum']]),
    );
    expect(screen.queryByRole('button', { name: 'New task' })).toBeNull();
  });

  it('shows a manager with a role only at the contest its buttons', async () => {
    server.use(...onlyAtSpring, standingList, ...repoFiles);
    renderApp(CONTEST);

    expect(await screen.findByRole('button', { name: 'New task' })).toBeVisible();
    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    expect(within(row).getAllByRole('button').length).toBeGreaterThan(0);
  });
});

describe("a task's place in the contest, changed from its row", () => {
  /** The contest's settings, each save taken; each save's body. */
  function settingsSaved(current?: Record<string, unknown>) {
    const backend = contestSettings({ current });
    server.use(...backend.handlers);
    return backend.sent;
  }

  it('saves the due time chosen, exactly', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    const sent = settingsSaved();
    const user = userEvent.setup();
    renderApp(CONTEST);

    await user.click(
      await screen.findByRole('button', { name: 'Change A · sort in this contest' }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'A · sort in this contest',
    });
    const due = await within(dialog).findByRole('radiogroup', { name: 'Due' });
    await user.click(within(due).getByRole('radio', { name: 'At a time' }));
    await user.click(within(dialog).getByRole('button', { name: 'Save' }));

    expect(await within(dialog).findByText('Saved.')).toBeVisible();
    const [saved] = sent;
    expect(saved?.values).toEqual({
      ...contestValues,
      tasks: [
        { id: 'sort', due: isoOf(localOf('2026-10-15T09:00:00Z')) },
        { id: 'sum' },
      ],
    });
  });

  it('saves no time left empty after At a time, and no marks that are no whole number', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    const sent = settingsSaved({
      ...contestValues,
      tasks: [{ id: 'sort', marks: 2 }, { id: 'sum' }],
    });
    const user = userEvent.setup();
    renderApp(CONTEST);
    await user.click(
      await screen.findByRole('button', { name: 'Change A · sort in this contest' }),
    );
    const dialog = within(
      await screen.findByRole('dialog', { name: 'A · sort in this contest' }),
    );
    const save = await dialog.findByRole('button', { name: 'Save' });
    const marks = dialog.getByRole('textbox', {
      name: 'Submissions each contestant may mark',
    });
    fireEvent.change(marks, { target: { value: '3' } });

    for (const [name, field] of [
      ['Opens', /^Opens at/],
      ['Due', /^Due at/],
      ['Closes', /^Closes at/],
    ] as const) {
      const radios = within(dialog.getByRole('radiogroup', { name }));
      await user.click(radios.getByRole('radio', { name: 'At a time' }));
      const time = dialog.getByLabelText(field);
      fireEvent.change(time, { target: { value: '' } });
      expect(time).toBeInvalid();
      expect(dialog.getByText('Choose a time, or pick another option.')).toBeVisible();
      expect(save).toBeDisabled();
      const [other] = radios.getAllByRole('radio');
      if (other !== undefined) await user.click(other);
      expect(save).toBeEnabled();
    }

    fireEvent.change(marks, { target: { value: 'two' } });
    expect(dialog.getByText('Enter a whole number, such as 2.')).toBeVisible();
    expect(marks).toBeInvalid();
    expect(save).toBeDisabled();
    fireEvent.change(marks, { target: { value: '4' } });
    await user.click(save);

    expect(await dialog.findByText('Saved.')).toBeVisible();
    expect(sent[0]?.values['tasks']).toEqual([{ id: 'sort', marks: 4 }, { id: 'sum' }]);
  });

  it('asks before the dialog closes or the page is left with times not saved', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    settingsSaved();
    const user = userEvent.setup();
    const { router } = renderApp(CONTEST);
    await user.click(
      await screen.findByRole('button', { name: 'Change A · sort in this contest' }),
    );
    const named = { name: 'A · sort in this contest' };
    const dialog = within(await screen.findByRole('dialog', named));
    const due = within(await dialog.findByRole('radiogroup', { name: 'Due' }));
    await user.click(due.getByRole('radio', { name: 'At a time' }));

    await expectAskedToLeave(router, 'Your changes to the timeline');

    await user.click(dialog.getByRole('button', { name: 'Close' }));
    const asked = within(
      await screen.findByRole('dialog', { name: 'Close without saving?' }),
    );
    await user.click(asked.getByRole('button', { name: 'Stay' }));
    expect(due.getByRole('radio', { name: 'At a time' })).toBeChecked();

    await user.click(dialog.getByRole('button', { name: 'Save' }));
    await dialog.findByText('Saved.');
    await user.click(dialog.getByRole('button', { name: 'Close' }));
    await waitFor(() => expect(screen.queryByRole('dialog', named)).toBeNull());
    await expectLeavesAtOnce(router);
  });

  describe('while the live stream is open', () => {
    beforeEach(fakeLiveStream);
    afterEach(realLiveStream);

    it('keeps the timeline of the task it was opened for when the tasks are put in another order', async () => {
      let listed = standings;
      server.use(
        signedIn,
        http.get(`${CONTEST_API}/organise/tasks`, () => HttpResponse.json(listed)),
        ...repoFiles,
      );
      settingsSaved();
      const user = userEvent.setup();
      renderApp(CONTEST);
      await user.click(
        await screen.findByRole('button', { name: 'Change A · sort in this contest' }),
      );
      const dialog = await screen.findByRole('dialog', {
        name: 'A · sort in this contest',
      });
      const due = within(
        await within(dialog).findByRole('radiogroup', { name: 'Due' }),
      );
      await user.click(due.getByRole('radio', { name: 'At a time' }));
      openStream();

      listed = [...standings]
        .reverse()
        .map((standing, at) => ({ ...standing, label: at === 0 ? 'A' : 'B' }));
      await afterAnswers(comeBackToTab);

      expect(dialog).toHaveAccessibleName('B · sort in this contest');
      expect(due.getByRole('radio', { name: 'At a time' })).toBeChecked();
    });
  });

  it('offers when the task opens, falls due and closes, and no marks while no leaderboard reads them', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    settingsSaved();
    const user = userEvent.setup();
    renderApp(CONTEST);

    await user.click(
      await screen.findByRole('button', { name: 'Change B · sum in this contest' }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'B · sum in this contest',
    });
    for (const name of ['Opens', 'Due', 'Closes']) {
      expect(await within(dialog).findByRole('radiogroup', { name })).toBeVisible();
    }
    expect(
      within(dialog).queryByRole('textbox', {
        name: /Submissions each contestant may mark/,
      }),
    ).toBeNull();
  });

  it('moves a task down the list from its row, which saves at once', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    const sent = settingsSaved();
    const user = userEvent.setup();
    renderApp(CONTEST);

    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    expect(
      within(row).getByRole('button', { name: 'Move A · sort up' }),
    ).toBeDisabled();
    await user.click(within(row).getByRole('button', { name: 'Move A · sort down' }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.values['tasks']).toEqual([{ id: 'sum' }, { id: 'sort' }]);
    expect(
      within(screen.getByRole('listitem', { name: 'B · sum' })).getByRole('button', {
        name: 'Move B · sum down',
      }),
    ).toBeDisabled();
  });

  it('moves nothing when someone else changed the tasks first, and reads the list again to move from', async () => {
    let reads = 0;
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/organise/tasks`, () => {
        reads += 1;
        return HttpResponse.json(standings);
      }),
      ...repoFiles,
    );
    const backend = contestSettings({
      conflictWith: {
        ...contestValues,
        tasks: [{ id: 'sort', marks: 2 }, { id: 'sum' }],
      },
    });
    server.use(...backend.handlers);
    const user = userEvent.setup();
    renderApp(CONTEST);

    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    const before = reads;
    await user.click(within(row).getByRole('button', { name: 'Move A · sort down' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The tasks changed since this page read them, so nothing was moved. The list now shows them as they are. Move the task again if you still want to.',
    );
    await waitFor(() => expect(reads).toBeGreaterThan(before));
    expect(backend.sent).toHaveLength(1);
  });

  it('asks before a move once the contest has started, saying which letters change', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    const sent = settingsSaved({
      name: 'Spring',
      start: '2020-01-01T09:00:00Z',
      end: '2099-01-01T09:00:00Z',
      state: 'published',
      tasks: [{ id: 'sort' }, { id: 'sum' }],
    });
    const user = userEvent.setup();
    renderApp(CONTEST);

    const row = await screen.findByRole('listitem', { name: 'B · sum' });
    await user.click(within(row).getByRole('button', { name: 'Move B · sum up' }));
    const asked = await screen.findByRole('dialog', { name: 'Move B · sum up?' });
    expect(asked).toHaveTextContent(
      'The contest has started, so contestants see this at once: B · sum becomes A, and A · sort becomes B. The leaderboards, the contest’s page and every announcement or question that names a task by its letter go by the new letters.',
    );
    await user.click(within(asked).getByRole('button', { name: 'Cancel' }));
    expect(sent).toEqual([]);

    await user.click(within(row).getByRole('button', { name: 'Move B · sum up' }));
    await user.click(
      within(await screen.findByRole('dialog', { name: 'Move B · sum up?' })).getByRole(
        'button',
        { name: 'Move it up' },
      ),
    );
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.values['tasks']).toEqual([{ id: 'sum' }, { id: 'sort' }]);
  });

  it('opens the dialog from the row’s second line, which ends in Change, and has no Edit button', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    settingsSaved();
    renderApp(CONTEST);

    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    const line = within(row).getByRole('button', {
      name: 'Change A · sort in this contest',
    });
    expect(line).toHaveTextContent(/open for the whole contest.*·Change$/);
    expect(within(row).queryByRole('button', { name: /^Edit/ })).toBeNull();
  });

  it('offers no arrows while the contest has one task', async () => {
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/organise/tasks`, () =>
        HttpResponse.json(standings.slice(0, 1)),
      ),
      ...repoFiles,
    );
    settingsSaved();
    renderApp(CONTEST);

    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    expect(within(row).queryByRole('button', { name: /^Move/ })).toBeNull();
    expect(
      within(row).getByRole('button', { name: 'Change A · sort in this contest' }),
    ).toBeVisible();
  });

  it('moves the task whose arrow was pressed, wherever the list read fresh has it', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    // Someone else put a task ahead of sort since the page read its list.
    const sent = settingsSaved({
      name: 'Spring',
      tasks: [{ id: 'extra' }, { id: 'sort' }, { id: 'sum' }],
    });
    const user = userEvent.setup();
    renderApp(CONTEST);

    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    await user.click(within(row).getByRole('button', { name: 'Move A · sort down' }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.values['tasks']).toEqual([
      { id: 'extra' },
      { id: 'sum' },
      { id: 'sort' },
    ]);
  });

  it("opens a task's dialog from a link that names one of its fields", async () => {
    server.use(signedIn, standingList, ...repoFiles);
    settingsSaved();
    renderApp(`${CONTEST}?part=tasks&field=due&item=0`);

    const dialog = await screen.findByRole('dialog', {
      name: 'A · sort in this contest',
    });
    await waitFor(() =>
      expect(within(dialog).getByRole('radio', { name: 'No due time' })).toHaveFocus(),
    );
  });

  it("opens a task's dialog from such a link followed while the page is open", async () => {
    server.use(signedIn, standingList, ...repoFiles);
    settingsSaved();
    const { router } = renderApp(CONTEST);
    await screen.findByRole('listitem', { name: 'B · sum' });

    await router.navigate(`${CONTEST}?part=tasks&field=closes&item=1`);

    expect(
      await screen.findByRole('dialog', { name: 'B · sum in this contest' }),
    ).toBeVisible();
  });

  it('offers an observer the line as text, with no way to change or move a task', async () => {
    server.use(...signedInAs('observer'), standingList, ...repoFiles);
    renderApp(CONTEST);

    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    expect(within(row).getByText(/open for the whole contest/)).toBeVisible();
    expect(within(row).queryByRole('button')).toBeNull();
  });
});

describe("the contest's sections", () => {
  it('gives each section a card going to its page, in the order of its sections', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    renderApp(CONTEST);

    const cards = await screen.findByRole('group', { name: "The contest's sections" });
    const titles = within(cards)
      .getAllByRole('heading', { level: 2 })
      .map((heading) => within(heading).getByRole('link'));
    const grid = CONTEST_SECTIONS.filter((section) => section.card === 'grid');
    expect(titles.map((link) => link.textContent)).toEqual(
      grid.map((section) => section.label),
    );
    expect(titles.map((link) => link.getAttribute('href'))).toEqual(
      grid.map((section) => `${CONTEST}/${section.segment}`),
    );
  });

  it('says how many gradings failed, linking to them on Gradings, and nothing while none has', async () => {
    let failed = 2;
    server.use(
      signedIn,
      standingList,
      http.get(`${CONTEST_API}/gradings/queue`, () =>
        HttpResponse.json({ queued: 0, dispatched: 0, failed, total: 6 }),
      ),
    );
    const { unmount } = renderApp(CONTEST);

    const notice = await screen.findByRole('region', { name: 'Failed gradings' });
    expect(notice).toHaveTextContent("2 gradings failed on Unicon's side.");
    expect(notice).toHaveTextContent(
      'Unicon tries a failed grading again once by itself. If that fails too, it waits for you to retry or cancel it; meanwhile its contestant sees “Grading delayed”.',
    );
    expect(
      within(notice).getByRole('link', { name: 'Show the failed gradings' }),
    ).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/gradings?status=system_error&latest=true',
    );
    unmount();

    failed = 0;
    renderApp(CONTEST);
    expect(
      await within(await screen.findByRole('region', { name: 'Gradings' })).findByText(
        'Nothing is waiting to be graded.',
      ),
    ).toBeVisible();
    expect(screen.queryByRole('region', { name: 'Failed gradings' })).toBeNull();
  });

  it('says on each card whether it needs going into', async () => {
    server.use(
      signedIn,
      standingList,
      ...repoFiles,
      http.get(`${CONTEST_API}/gradings/queue`, () =>
        HttpResponse.json({ queued: 3, dispatched: 1, failed: 0, total: 6 }),
      ),
      http.get(`${CONTEST_API}/announcements`, () =>
        HttpResponse.json([
          { number: 1, title: 'Welcome', body: '', closed: false },
          { number: 2, title: 'Task B fixed', body: '', closed: false },
        ]),
      ),
    );
    renderApp(CONTEST);

    const says = async (name: string, line: string) =>
      expect(
        await within(await screen.findByRole('region', { name })).findByText(line),
      ).toBeVisible();
    await says('How people enter', '1 way in: a sign-up.');
    await says('Contestants', 'Nobody has registered yet.');
    await says('Gradings', '4 waiting to be graded, 1 of them sent to a machine.');
    await says('Announcements', '2 posted; the latest is “Task B fixed”.');
    await says('Questions', 'Nobody has asked anything yet.');
    await says('Leaderboards', 'No freeze.');
    await says('Contest organisers', '0 organisers');
    // A contest holds no file but its settings, so it has no Files card.
    expect(screen.queryByRole('region', { name: 'Files' })).toBeNull();
    // No button and no form on the page but the tasks' one button.
    const sections = screen.getByRole('group', { name: "The contest's sections" });
    expect(within(sections).queryByRole('button')).toBeNull();
    expect(screen.queryByRole('form')).toBeNull();
  });

  it.each([
    ['before it begins', {}, 'Will freeze on FROM, until a manager ends it.'],
    [
      'while it lasts',
      { from: '2026-01-03T08:00:00Z', active: true },
      'Frozen since FROM, until a manager ends it.',
    ],
    [
      'before it begins, with an end',
      { until: '2030-10-01T14:00:00Z' },
      'Will freeze on FROM, until UNTIL.',
    ],
    [
      'past its end',
      { from: '2026-01-03T08:00:00Z', until: '2026-01-03T10:00:00Z' },
      'The freeze ended UNTIL.',
    ],
    [
      'ended early',
      {
        from: '2026-01-03T08:00:00Z',
        ended_at: '2026-01-03T09:00:00Z',
        ended_by: 7,
        ended_by_name: 'kenny',
      },
      'The freeze ended ENDED, by kenny.',
    ],
  ])('says of the freeze %s where it stands', async (_, given, line) => {
    const state = {
      from: '2030-10-01T13:00:00Z',
      until: 'organisers',
      active: false,
      ended_at: null,
      ended_by: null,
      ended_by_name: null,
      ...given,
    };
    const at = (time: string | null) => formatDateTime(time ?? '');
    server.use(
      signedIn,
      standingList,
      ...repoFiles,
      http.get('/api/v1/orgs/:org/contests/:contest/freeze', () =>
        HttpResponse.json(state),
      ),
    );
    renderApp(CONTEST);
    const said = line
      .replace('FROM', () => at(state.from))
      .replace('UNTIL', () => at(state.until))
      .replace('ENDED', () => at(state.ended_at));
    expect(
      await within(
        await screen.findByRole('region', { name: 'Leaderboards' }),
      ).findByText(said),
    ).toBeVisible();
  });

  it('asks before ending a freeze', async () => {
    const user = userEvent.setup();
    let ended = false;
    server.use(
      signedIn,
      standingList,
      ...repoFiles,
      http.get('/api/v1/orgs/:org/contests/:contest/freeze', () =>
        HttpResponse.json(
          ended
            ? {
                from: '2030-10-01T13:00:00Z',
                until: 'organisers',
                active: false,
                ended_at: '2026-10-25T01:00:00Z',
                ended_by: 7,
                ended_by_name: 'kenny',
              }
            : {
                from: '2030-10-01T13:00:00Z',
                until: 'organisers',
                active: true,
                ended_at: null,
                ended_by: null,
                ended_by_name: null,
              },
        ),
      ),
      http.post(
        '/api/v1/orgs/:org/contests/:contest/freeze/end',
        async ({ request }) => {
          const body = (await request.json()) as { confirm: boolean };
          if (!body.confirm) {
            return problem(409, 'confirmation_required', {
              detail: 'Every row becomes visible, and this freeze cannot be put back.',
            });
          }
          ended = true;
          return HttpResponse.json({
            from: '2030-10-01T13:00:00Z',
            until: 'organisers',
            active: false,
            ended_at: '2026-10-25T01:00:00Z',
            ended_by: 7,
            ended_by_name: 'kenny',
          });
        },
      ),
    );
    renderApp(CONTEST);
    const leaderboards = await screen.findByRole('region', { name: 'Leaderboards' });
    await user.click(
      await within(leaderboards).findByRole('button', { name: 'End the freeze now' }),
    );
    expect(
      await screen.findByText(
        'Every row becomes visible, and this freeze cannot be put back.',
      ),
    ).toBeVisible();
    await user.click(
      within(screen.getByRole('dialog')).getByRole('button', {
        name: 'End the freeze now',
      }),
    );
    expect(
      await within(leaderboards).findByText(/^The freeze ended .*, by kenny\.$/),
    ).toBeVisible();
    expect(
      within(leaderboards).queryByRole('button', { name: 'End the freeze now' }),
    ).toBeNull();
  });

  const FREEZE = '/api/v1/orgs/:org/contests/:contest/freeze';
  const frozen = {
    from: '2026-01-03T08:00:00Z',
    until: 'organisers',
    active: true,
    ended_at: null,
    ended_by: null,
    ended_by_name: null,
  };

  it('says in the question that a freeze could not be ended', async () => {
    const user = userEvent.setup();
    server.use(
      signedIn,
      standingList,
      ...repoFiles,
      http.get(FREEZE, () => HttpResponse.json(frozen)),
      http.post(`${FREEZE}/end`, async ({ request }) =>
        ((await request.json()) as { confirm: boolean }).confirm
          ? problem(503, 'unavailable')
          : problem(409, 'confirmation_required', { detail: 'Every row is shown.' }),
      ),
    );
    renderApp(CONTEST);
    await user.click(await screen.findByRole('button', { name: 'End the freeze now' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(
      within(dialog).getByRole('button', { name: 'End the freeze now' }),
    );
    expect(await within(dialog).findByText('Couldn’t change the freeze')).toBeVisible();
    expect(screen.getAllByText('Couldn’t change the freeze')).toHaveLength(1);
  });

  it('gives no button to end a freeze to an organiser who is no manager', async () => {
    server.use(
      ...signedInAs('observer'),
      standingList,
      ...repoFiles,
      http.get(FREEZE, () => HttpResponse.json(frozen)),
    );
    renderApp(CONTEST);
    expect(await screen.findByText(/^Frozen since /)).toBeVisible();
    expect(screen.queryByRole('button', { name: 'End the freeze now' })).toBeNull();
  });

  describe('left open', () => {
    withFakeTimers();

    it('says that the freeze has begun, and offers to end it, within half a minute', async () => {
      let state = { ...frozen, from: '2030-10-01T13:00:00Z', active: false };
      server.use(
        signedIn,
        standingList,
        ...repoFiles,
        http.get(FREEZE, () => HttpResponse.json(state)),
      );
      renderApp(CONTEST);
      expect(await screen.findByText(/^Will freeze on /)).toBeVisible();
      state = frozen;
      await passTime(30_000);
      expect(
        await screen.findByRole('button', { name: 'End the freeze now' }),
      ).toBeVisible();
    });
  });
});

describe('creating a task', () => {
  /**
   * The standings and the create beside them, as the backend keeps them: the
   * create adds the task to `contest.yaml`'s tasks before it answers, so the
   * standings list it from then on, never published.
   */
  function standingsAndCreate(answer?: () => Response) {
    const listed = [...standings];
    const sent: unknown[] = [];
    server.use(
      http.get(`${CONTEST_API}/organise/tasks`, () => HttpResponse.json(listed)),
      http.post(`${CONTEST_API}/tasks`, async ({ request }) => {
        const refused = answer?.();
        if (refused !== undefined) return refused;
        const body = (await request.json()) as { name: string };
        sent.push(body);
        listed.push({
          task: { name: body.name },
          label: 'C',
          withdrawn: false,
          submissions: 0,
          take_out: 'remove',
          marks: null,
          state: {
            head: 'a1',
            latest: null,
            draft: false,
            errors: [],
            statement_written: false,
            head_statement_written: false,
            missing: [],
            toolchains: {},
            results: { history: [], released: false },
            may: taskMay('admin'),
          },
          timeline: {
            release_at: '2026-10-01T09:00:00Z',
            due: null,
            closes: '2026-10-15T09:00:00Z',
          },
        });
        return HttpResponse.json({ name: body.name }, { status: 201 });
      }),
    );
    return sent;
  }

  async function submitTask(name: string, title = '') {
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'New task' }));
    const form = screen.getByRole('form', { name: 'New task' });
    await user.type(within(form).getByRole('textbox', { name: /^Name/ }), name);
    if (title !== '') {
      await user.type(within(form).getByRole('textbox', { name: /^Title/ }), title);
    }
    await user.click(within(form).getByRole('button', { name: 'Create task' }));
    return form;
  }

  it('sends the name and title, closes the form and lists the new task', async () => {
    server.use(signedIn, ...repoFiles);
    const sent = standingsAndCreate();
    renderApp(CONTEST);

    const form = await submitTask('max', 'Maximum');

    const list = screen.getByRole('list', { name: 'Tasks' });
    expect(await within(list).findByRole('link', { name: 'C · max' })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/tasks/max',
    );
    expect(within(list).getByRole('listitem', { name: 'C · max' })).toHaveTextContent(
      'Never published',
    );
    expect(sent).toEqual([{ name: 'max', title: 'Maximum' }]);
    expect(form).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New task' })).toHaveFocus();
  });

  it('reads again what keeps the contest from opening once the task is made', async () => {
    server.use(signedIn, ...repoFiles);
    const sent = standingsAndCreate();
    server.use(
      http.get(`${CONTEST_API}/settings`, () =>
        HttpResponse.json(
          settingsOf(contestValues, 'token-1', undefined, [
            sent.length === 0
              ? { text: 'The contest has no tasks yet.', task: null, card: 'tasks' }
              : { text: 'A · max: it is not published yet.', task: 'max', card: null },
          ]),
        ),
      ),
    );
    renderApp(CONTEST);
    const status = await screen.findByRole('region', { name: 'Status' });
    expect(
      await within(status).findByText('The contest has no tasks yet.'),
    ).toBeVisible();

    await submitTask('max');

    expect(
      await within(status).findByText('A · max: it is not published yet.'),
    ).toBeVisible();
    expect(within(status).queryByText('The contest has no tasks yet.')).toBeNull();
  });

  it('names the workflow chosen in the new task’s first save', async () => {
    server.use(signedIn, ...repoFiles);
    standingsAndCreate();
    const saves: SaveRequest[] = [];
    server.use(
      http.get('/api/v1/workflow-search', () =>
        HttpResponse.json({
          items: [
            workflowItem({
              owner: 'unicon',
              name: 'classic',
              versions: ['v4'],
              editable: false,
            }),
            workflowItem({
              owner: 'unicon',
              name: 'classic-folder',
              editable: false,
            }),
          ],
          next: null,
        }),
      ),
      http.get('/api/v1/orgs/acme/contests/spring/tasks/max/request', () =>
        HttpResponse.json(taskRequestOf({ name: 'max' }, 'token-new')),
      ),
      http.post(
        '/api/v1/orgs/acme/contests/spring/tasks/max/save',
        async ({ request }) => {
          saves.push((await request.json()) as (typeof saves)[number]);
          return HttpResponse.json(published({ number: 1, grading_changed: true }));
        },
      ),
    );
    renderApp(CONTEST);

    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'New task' }));
    const form = screen.getByRole('form', { name: 'New task' });
    await user.type(within(form).getByRole('textbox', { name: /^Name/ }), 'max');
    await user.click(
      await within(form).findByRole('button', { name: 'Choose a workflow' }),
    );
    await user.click(
      await screen.findByRole('button', { name: 'Choose unicon/classic-folder' }),
    );
    await user.click(within(form).getByRole('button', { name: 'Create task' }));

    await expect.poll(() => saves.length).toBe(1);
    const change = saves[0]?.request;
    expect(saves[0]?.changes).toEqual([]);
    expect(change?.token).toBe('token-new');
    expect(change?.request).toEqual({
      name: 'max',
      workflow: 'unicon/classic-folder@v1',
    });
  });

  it('offers the workflows the organiser may read, and no other', async () => {
    server.use(signedIn, ...repoFiles);
    standingsAndCreate();
    server.use(
      http.get('/api/v1/workflow-search', () =>
        HttpResponse.json({
          items: [
            workflowItem({
              owner: 'unicon',
              name: 'classic',
              versions: ['v2'],
              editable: false,
            }),
          ],
          next: null,
        }),
      ),
    );
    renderApp(CONTEST);

    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'New task' }));
    const form = screen.getByRole('form', { name: 'New task' });
    await user.click(
      await within(form).findByRole('button', { name: 'Choose a workflow' }),
    );
    const workflow = await screen.findByRole('dialog', { name: 'Find a workflow' });
    expect(
      await within(workflow).findByRole('button', { name: 'Choose unicon/classic' }),
    ).toBeVisible();
    expect(
      within(workflow).queryByRole('button', { name: 'Choose unicon/classic-folder' }),
    ).toBeNull();
  });

  it('sends no title when none was given', async () => {
    server.use(signedIn, ...repoFiles);
    const sent = standingsAndCreate();
    renderApp(CONTEST);

    await submitTask('max');

    expect(await screen.findByRole('button', { name: 'New task' })).toBeVisible();
    expect(sent).toEqual([{ name: 'max', title: null }]);
  });

  it('shows a taken name beside the form, keeping what was typed', async () => {
    server.use(signedIn, ...repoFiles);
    standingsAndCreate(() =>
      problem(409, 'conflict', {
        detail: 'The task acme/spring/sum already exists.',
      }),
    );
    renderApp(CONTEST);

    const form = await submitTask('sum');

    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'The task acme/spring/sum already exists.',
    );
    expect(within(form).getByRole('textbox', { name: /^Name/ })).toHaveValue('sum');
  });
});

describe('taking a task out of the contest', () => {
  /** The spring contest's tasks, `sort` as `change` makes it. */
  function sortAs(change: Partial<TaskStanding>) {
    const [sort, ...rest] = standings;
    if (sort === undefined) throw new Error('sort is listed');
    return http.get(`${CONTEST_API}/organise/tasks`, () =>
      HttpResponse.json([{ ...sort, ...change }, ...rest]),
    );
  }

  /** Each take-out asked, and its answer: done, unless `answer` refuses it. */
  function takeOuts(answer?: (asked: number) => Response | undefined) {
    const sent: unknown[] = [];
    server.use(
      http.post(`${CONTEST_API}/tasks/:task/take-out`, async ({ request, params }) => {
        const body = (await request.json()) as { confirmed: string };
        sent.push({ task: params['task'], ...body });
        return answer?.(sent.length) ?? HttpResponse.json({ done: body.confirmed });
      }),
    );
    return sent;
  }

  async function openDialog(user: ReturnType<typeof userEvent.setup>) {
    await user.click(
      await screen.findByRole('button', { name: 'Change A · sort in this contest' }),
    );
    return screen.findByRole('dialog', { name: 'A · sort in this contest' });
  }

  it('removes a task nobody has submitted to, after saying it is deleted for good', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    const sent = takeOuts();
    const user = userEvent.setup();
    renderApp(CONTEST);

    const dialog = await openDialog(user);
    expect(within(dialog).queryByText(/cannot be taken out/)).toBeNull();
    await user.click(
      within(dialog).getByRole('button', { name: 'Remove A · sort from the contest' }),
    );
    const asked = await screen.findByRole('dialog', {
      name: 'Remove A · sort from the contest?',
    });
    expect(asked).toHaveTextContent(
      'Nobody has submitted to A · sort. Removing it deletes the task and its files for good, and the tasks after it each move up a letter.',
    );
    expect(asked).toHaveTextContent('This cannot be undone.');
    await user.click(within(asked).getByRole('button', { name: 'Remove it' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(sent).toEqual([{ task: 'sort', confirmed: 'remove' }]);
  });

  it('goes back to the timeline from the question on Not now', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    const sent = takeOuts();
    const user = userEvent.setup();
    renderApp(CONTEST);

    const dialog = await openDialog(user);
    await user.click(
      within(dialog).getByRole('button', { name: 'Remove A · sort from the contest' }),
    );
    const asked = await screen.findByRole('dialog', {
      name: 'Remove A · sort from the contest?',
    });
    await user.click(within(asked).getByRole('button', { name: 'Not now' }));

    expect(
      await screen.findByRole('dialog', { name: 'A · sort in this contest' }),
    ).toBeVisible();
    expect(sent).toEqual([]);
  });

  it('withdraws a task with submissions, saying what contestants lose and that it can be put back', async () => {
    server.use(
      signedIn,
      sortAs({ submissions: 14, take_out: 'withdraw' }),
      ...repoFiles,
    );
    const sent = takeOuts();
    const user = userEvent.setup();
    renderApp(CONTEST);

    const dialog = await openDialog(user);
    await user.click(
      within(dialog).getByRole('button', {
        name: 'Withdraw A · sort from the contest',
      }),
    );
    const asked = await screen.findByRole('dialog', {
      name: 'Withdraw A · sort from the contest?',
    });
    expect(asked).toHaveTextContent(
      'A · sort has 14 submissions. Withdrawing it hides it from contestants and takes its points off every leaderboard. Its submissions are kept, and you can put it back.',
    );
    await user.click(within(asked).getByRole('button', { name: 'Withdraw it' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(sent).toEqual([{ task: 'sort', confirmed: 'withdraw' }]);
  });

  it('asks again when someone submitted since the dialog opened, then withdraws', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    const sent = takeOuts((asked) =>
      asked === 1
        ? problem(409, 'take_out_changed', {
            detail: 'sort has 1 submission now, so it can no longer be removed.',
            submissions: 1,
            take_out: 'withdraw',
          })
        : undefined,
    );
    const user = userEvent.setup();
    renderApp(CONTEST);

    const dialog = await openDialog(user);
    await user.click(
      within(dialog).getByRole('button', { name: 'Remove A · sort from the contest' }),
    );
    await user.click(
      within(
        await screen.findByRole('dialog', {
          name: 'Remove A · sort from the contest?',
        }),
      ).getByRole('button', { name: 'Remove it' }),
    );
    const again = await screen.findByRole('dialog', {
      name: 'Withdraw A · sort from the contest?',
    });
    expect(again).toHaveTextContent(
      'Someone has submitted to A · sort since this dialog opened, so it can no longer be removed, only withdrawn.',
    );
    expect(again).toHaveTextContent('A · sort has 1 submission.');
    await user.click(within(again).getByRole('button', { name: 'Withdraw it' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(sent).toEqual([
      { task: 'sort', confirmed: 'remove' },
      { task: 'sort', confirmed: 'withdraw' },
    ]);
  });

  it('says which leaderboard stands in the way of removing a task, with the way to it', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    takeOuts(() =>
      problem(409, 'take_out_refused', {
        detail:
          "The leaderboard Practice reads the results of sort. Take sort out of that leaderboard's columns first, then remove the task.",
        leaderboards: ['Practice'],
      }),
    );
    const user = userEvent.setup();
    renderApp(CONTEST);

    const dialog = await openDialog(user);
    await user.click(
      within(dialog).getByRole('button', { name: 'Remove A · sort from the contest' }),
    );
    const asked = await screen.findByRole('dialog', {
      name: 'Remove A · sort from the contest?',
    });
    await user.click(within(asked).getByRole('button', { name: 'Remove it' }));

    const alert = await within(asked).findByRole('alert');
    expect(alert).toHaveTextContent(
      "The leaderboard Practice reads the results of sort. Take sort out of that leaderboard's columns first, then remove the task.",
    );
    expect(
      within(alert).getByRole('link', { name: 'Open Leaderboards' }),
    ).toHaveAttribute('href', '/orgs/acme/contests/spring/leaderboards');
  });

  it('marks a withdrawn task on its row, and puts it back from there after asking', async () => {
    server.use(
      signedIn,
      sortAs({ withdrawn: true, submissions: 14, take_out: null }),
      ...repoFiles,
    );
    const sent: string[] = [];
    server.use(
      http.post(`${CONTEST_API}/tasks/:task/put-back`, ({ params }) => {
        sent.push(String(params['task']));
        return HttpResponse.json({
          notes: ['The leaderboard Standings counts sort again.'],
        });
      }),
    );
    const user = userEvent.setup();
    renderApp(CONTEST);

    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    expect(within(row).getByText('Withdrawn')).toBeVisible();
    await user.click(
      within(row).getByRole('button', { name: 'Put A · sort back in the contest' }),
    );
    const asked = await screen.findByRole('dialog', {
      name: 'Put A · sort back in the contest?',
    });
    expect(asked).toHaveTextContent(
      'Contestants see it again and can submit to it while it is open, and every leaderboard counts it as before, its submissions included.',
    );
    await user.click(within(asked).getByRole('button', { name: 'Put it back' }));

    const back = await screen.findByRole('dialog', {
      name: 'A · sort is back in the contest',
    });
    expect(
      within(back).getByRole('list', { name: 'About the leaderboards' }),
    ).toHaveTextContent('The leaderboard Standings counts sort again.');
    expect(sent).toEqual(['sort']);
    await user.click(within(back).getByRole('button', { name: 'Done' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('says why a withdrawn task cannot go back as the settings stand', async () => {
    server.use(
      signedIn,
      sortAs({ withdrawn: true, submissions: 14, take_out: null }),
      ...repoFiles,
      http.post(`${CONTEST_API}/tasks/:task/put-back`, () =>
        problem(422, 'invalid_definition', {
          errors: [
            {
              path: ['tasks', 0, 'release_at'],
              message: 'sort was released already; its release cannot move later.',
            },
          ],
        }),
      ),
    );
    const user = userEvent.setup();
    renderApp(CONTEST);

    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    await user.click(
      within(row).getByRole('button', { name: 'Put A · sort back in the contest' }),
    );
    const asked = await screen.findByRole('dialog', {
      name: 'Put A · sort back in the contest?',
    });
    await user.click(within(asked).getByRole('button', { name: 'Put it back' }));

    const alert = await within(asked).findByRole('alert');
    expect(alert).toHaveTextContent('invalid_definition detail');
    expect(alert).toHaveTextContent(
      'sort was released already; its release cannot move later.',
    );
  });

  it('says in the dialog of a withdrawn task what that means, with the way to put it back', async () => {
    server.use(
      signedIn,
      sortAs({ withdrawn: true, submissions: 14, take_out: null }),
      ...repoFiles,
    );
    const user = userEvent.setup();
    renderApp(CONTEST);

    const dialog = await openDialog(user);
    expect(dialog).toHaveTextContent(
      'Withdrawn: contestants do not see it, and no leaderboard counts it. Its 14 submissions are kept.',
    );
    expect(
      within(dialog).queryByRole('button', { name: /Withdraw A · sort/ }),
    ).toBeNull();
    await user.click(
      within(dialog).getByRole('button', { name: 'Put A · sort back in the contest' }),
    );
    expect(
      await screen.findByRole('dialog', { name: 'Put A · sort back in the contest?' }),
    ).toBeVisible();
  });
});

describe('tasks the settings do not list', () => {
  const NOTE =
    'Taking each of these out stopped halfway, or its entry was deleted from the contest’s settings.';

  /** The unlisted tasks as the server has them, `lost` until it is removed. */
  function unlisted(tasks: UnlistedTask[]) {
    const removed = new Set<unknown>();
    server.use(
      http.get(`${CONTEST_API}/organise/tasks/unlisted`, () =>
        HttpResponse.json(tasks.filter(({ task }) => !removed.has(task.name))),
      ),
      http.post(`${CONTEST_API}/tasks/:task/take-out`, async ({ request, params }) => {
        expect(await request.json()).toEqual({ confirmed: 'remove' });
        removed.add(params['task']);
        return HttpResponse.json({ done: 'remove' });
      }),
    );
    return removed;
  }
  const card = () => screen.findByRole('region', { name: 'Tasks not in the settings' });

  it('says why one is there and removes it, after asking', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    const removed = unlisted([{ task: { name: 'lost' }, submissions: 0 }]);
    const user = userEvent.setup();
    renderApp(CONTEST);

    const listed = await card();
    expect(listed).toHaveTextContent(NOTE);
    expect(within(listed).getByText('lost')).toBeVisible();
    await user.click(within(listed).getByRole('button', { name: 'Remove lost' }));
    const asked = await screen.findByRole('dialog', { name: 'Remove lost?' });
    expect(asked).toHaveTextContent(
      'This deletes the task and its files for good. It cannot be undone.',
    );
    expect(removed.size).toBe(0);
    await user.click(within(asked).getByRole('button', { name: 'Remove it' }));

    await waitFor(() =>
      expect(
        screen.queryByRole('region', { name: 'Tasks not in the settings' }),
      ).toBeNull(),
    );
    expect(screen.queryByRole('dialog')).toBeNull();
    expect([...removed]).toEqual(['lost']);
  });

  it('says how to list one with submissions again, which cannot be removed', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    unlisted([{ task: { name: 'lost' }, submissions: 3 }]);
    renderApp(CONTEST);

    const listed = await card();
    expect(listed).toHaveTextContent(
      'It has 3 submissions, so it cannot be removed. To list it again, add - id: lost under tasks in the stored settings.',
    );
    expect(
      within(listed).getByRole('link', { name: 'the stored settings' }),
    ).toBeVisible();
    expect(within(listed).queryByRole('button')).toBeNull();
  });

  it('is not asked for by an organiser who is not a manager', async () => {
    const asked: string[] = [];
    server.use(
      ...signedInAs('observer'),
      standingList,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks/unlisted`, ({ request }) => {
        asked.push(request.url);
        return problem(403, 'forbidden');
      }),
    );
    await afterAnswers(() => renderApp(CONTEST));
    expect(await screen.findByRole('link', { name: /sort/ })).toBeVisible();
    expect(asked).toEqual([]);
    expect(
      screen.queryByRole('region', { name: 'Tasks not in the settings' }),
    ).toBeNull();
  });

  it('keeps the question open with the server’s words when it refuses', async () => {
    server.use(signedIn, standingList, ...repoFiles);
    unlisted([{ task: { name: 'lost' }, submissions: 0 }]);
    server.use(
      http.post(`${CONTEST_API}/tasks/lost/take-out`, () =>
        problem(409, 'take_out_changed', {
          detail: 'lost has 1 submission now, so it can no longer be removed.',
        }),
      ),
    );
    const user = userEvent.setup();
    renderApp(CONTEST);

    await user.click(within(await card()).getByRole('button', { name: 'Remove lost' }));
    const asked = await screen.findByRole('dialog', { name: 'Remove lost?' });
    await user.click(within(asked).getByRole('button', { name: 'Remove it' }));
    expect(await within(asked).findByRole('alert')).toHaveTextContent(
      'lost has 1 submission now, so it can no longer be removed.',
    );
  });

  it('shows one whose removal just stopped halfway, once the dialog is closed', async () => {
    let left: UnlistedTask[] = [];
    server.use(
      signedIn,
      standingList,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks/unlisted`, () => HttpResponse.json(left)),
      http.post(`${CONTEST_API}/tasks/sort/take-out`, () => {
        left = [{ task: { name: 'sort' }, submissions: 0 }];
        return problem(502, 'forgejo_error');
      }),
    );
    const user = userEvent.setup();
    renderApp(CONTEST);

    await user.click(
      await screen.findByRole('button', { name: 'Change A · sort in this contest' }),
    );
    await user.click(
      await screen.findByRole('button', { name: 'Remove A · sort from the contest' }),
    );
    await user.click(await screen.findByRole('button', { name: 'Remove it' }));
    await screen.findByText('Couldn’t do that');
    await user.keyboard('{Escape}');
    expect(within(await card()).getByText('sort')).toBeVisible();
  });
});
