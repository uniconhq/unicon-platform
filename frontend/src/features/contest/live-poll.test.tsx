import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { screen } from '@testing-library/react';
import type { Announcement, Leaderboard } from '@/api/schema';
import { renderApp } from '@/test/render';
import { announcement, question, server, signedInAs } from '@/test/server';
import { fakeLiveStream, openStream, realLiveStream } from '@/test/live';
import {
  CONTEST_API,
  home,
  noSubmissions,
  registration,
  TASK_API,
  taskPage,
} from '@/test/contestant';
import { passTime, withFakeTimers } from '@/test/timers';

const GRADEBOOK: Leaderboard = {
  key: 'gradebook',
  title: 'Gradebook',
  audience: { who: 'contestants', rows: 'own' },
  as_organiser: false,
  headers: [
    {
      name: 'points',
      decimals: null,
      at_least: null,
      at_most: null,
      self_reported: [],
    },
  ],
  sort: [{ column: 'points', way: 'desc' }],
  dropped: [],
  frozen_from: null,
  rows: [
    {
      place: null,
      grading: null,
      frozen: 0,
      contestant: { id: 'ada', name: 'ada' },
      cells: [
        {
          column: 'points',
          number: '62',
          text: null,
          outcome: null,
          hidden: false,
          counted: [{ task: 'sum', number: 4 }],
          waiting: null,
        },
      ],
    },
  ],
};

// It tells this contestant of their own gradings and of releases, and of no
// other contestant's grading.
describe('a standing while the live stream is open', () => {
  withFakeTimers();
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  it('reads the leaderboards again every thirty seconds', async () => {
    let reads = 0;
    server.use(
      ...signedInAs(null, { roles: [] }),
      http.get('/api/v1/orgs/:org/contests/:contest/leaderboards', () => {
        reads += 1;
        return HttpResponse.json([GRADEBOOK]);
      }),
    );
    renderApp('/contests/acme/spring/leaderboards');
    expect(await screen.findByRole('table', { name: 'Gradebook' })).toBeVisible();
    openStream();
    expect(reads).toBe(1);
    await passTime(30_000);
    expect(reads).toBe(2);
  });

  it('reads the contest home again every thirty seconds while it shows a standing', async () => {
    let reads = 0;
    server.use(
      ...signedInAs(null, { roles: [] }),
      http.get(`${CONTEST_API}/home`, () => {
        reads += 1;
        return HttpResponse.json(
          home({
            registration: registration({ status: 'approved' }),
            standing: [GRADEBOOK],
          }),
        );
      }),
    );
    renderApp('/contests/acme/spring');
    expect(await screen.findByRole('table', { name: 'Gradebook' })).toBeVisible();
    openStream();
    const first = reads;
    await passTime(30_000);
    expect(reads).toBe(first + 1);
  });
});

// A connection can go silent without the browser ever saying that it closed.
describe('announcements while the live stream is open but says nothing', () => {
  withFakeTimers();
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  it.each([
    [
      'the contest’s page',
      '/contests/acme/spring',
      `${CONTEST_API}/home/announcements`,
    ],
    [
      'a task’s page',
      '/contests/acme/spring/tasks/sum',
      `${TASK_API}/page/announcements`,
    ],
  ])('show within a minute on %s', async (_page, at, read) => {
    let listed: Announcement[] = [];
    server.use(
      ...signedInAs(null, { roles: [] }),
      noSubmissions,
      http.get(`${CONTEST_API}/home`, () => HttpResponse.json(home())),
      http.get(`${TASK_API}/page`, () => HttpResponse.json(taskPage)),
      http.get(read, () => HttpResponse.json(listed)),
    );
    renderApp(at);
    await screen.findByRole('timer');
    openStream();
    listed = [announcement({ title: 'Bug in task A' })];
    await passTime(60_000);
    expect(await screen.findByText('Bug in task A')).toBeVisible();
  });
});

// The server finds out who a stream is for only every few minutes, so one let
// in since the page opened hears nothing of an answer till then.
describe('a question while the live stream is open', () => {
  withFakeTimers();
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  it('can be asked within thirty seconds of being approved', async () => {
    let status: 'pending' | 'approved' = 'pending';
    server.use(
      ...signedInAs(null, { roles: [] }),
      http.get(`${CONTEST_API}/home`, () =>
        HttpResponse.json(home({ registration: registration({ status }) })),
      ),
    );
    renderApp('/contests/acme/spring/questions');
    await screen.findByRole('link', { name: 'Back to the contest' });
    await passTime(100);
    openStream();
    expect(screen.queryByRole('form', { name: 'Ask' })).toBeNull();
    status = 'approved';
    await passTime(30_000);
    expect(await screen.findByRole('form', { name: 'Ask' })).toBeVisible();
  });

  it('shows its answer within thirty seconds', async () => {
    let answered = false;
    server.use(
      ...signedInAs(null, { roles: [] }),
      http.get(`${CONTEST_API}/home`, () =>
        HttpResponse.json(home({ registration: registration({ status: 'approved' }) })),
      ),
      http.get(`${CONTEST_API}/questions`, () =>
        HttpResponse.json([question({ answered, may_answer: false })]),
      ),
    );
    renderApp('/contests/acme/spring/questions');
    expect(await screen.findByText('Open')).toBeVisible();
    openStream();
    answered = true;
    await passTime(30_000);
    expect(await screen.findByText('Answered')).toBeVisible();
  });
});
