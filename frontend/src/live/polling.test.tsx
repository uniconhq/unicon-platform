import { act, screen, waitFor } from '@testing-library/react';
import { focusManager } from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  CONTEST_API,
  grading,
  submission,
  TASK_API,
  taskPage,
} from '@/test/contestant';
import { dropStream, fakeLiveStream, openStream, realLiveStream } from '@/test/live';
import { taskList } from '@/test/organiser';
import { renderApp } from '@/test/render';
import { server, signedIn } from '@/test/server';
import { passTime, withFakeTimers } from '@/test/timers';

const CONTEST = '/api/v1/orgs/acme/contests/spring';

const running = submission(1, grading({ status: 'grading' }));
const finished = submission(1, grading({ status: 'graded' }));

const entry = {
  task: 'sum',
  label: 'B',
  by: { contestant: 'e-ada', contestant_name: 'ada', user_id: 11, username: 'ada' },
  grading: {
    id: 'g1',
    submission_number: 1,
    submitted_at: '2026-09-26T10:00:00Z',
    publication: 2,
    attempt: 1,
    latest: true,
    status: 'running',
    error: null,
    queued_at: '2026-09-26T10:00:00Z',
    dispatched_at: '2026-09-26T10:00:01Z',
    started_at: '2026-09-26T10:00:02Z',
    finished_at: null,
    cancel_reason: null,
    automatic: false,
    change: null,
    previous: null,
    stands: null,
    submitted_by: 11,
  },
  may_manage: false,
  may: { retry: null, score_again: null, cancel: null },
};

const regrade = {
  id: 'r1',
  task: 'sum',
  label: 'B',
  publication: 2,
  cause: 'save',
  started_at: '2026-09-26T10:00:00Z',
  started_by_name: null,
  may_manage: false,
  running: true,
  graded: 0,
  total: 12,
  counts: { regraded: 0, new: 0, running: 12, failed: 0, over_limit: 0 },
};

const answers = (unfinished: boolean) => [
  signedIn,
  taskList,
  http.get(`${TASK_API}/page`, () => HttpResponse.json(taskPage)),
  http.get(`${TASK_API}/submissions`, () =>
    HttpResponse.json([unfinished ? running : finished]),
  ),
  http.get(`${TASK_API}/submissions/:number`, () =>
    HttpResponse.json(unfinished ? running : finished),
  ),
  http.get(`${CONTEST_API}/gradings`, () =>
    HttpResponse.json(unfinished ? [entry] : []),
  ),
  http.get(`${CONTEST_API}/gradings/queue`, () =>
    HttpResponse.json({
      queued: unfinished ? 1 : 0,
      dispatched: 0,
      failed: 0,
      total: 6,
    }),
  ),
  http.get(`${CONTEST_API}/gradings/regrades`, () =>
    HttpResponse.json(unfinished ? [regrade] : []),
  ),
  http.get(`${TASK_API}/gradings`, () => HttpResponse.json(unfinished ? [entry] : [])),
  http.get(`${TASK_API}/gradings/queue`, () =>
    HttpResponse.json({
      queued: unfinished ? 1 : 0,
      dispatched: 0,
      failed: 0,
      total: 1,
    }),
  ),
  http.get(`${TASK_API}/regrades/:regrade`, () =>
    HttpResponse.json({
      id: 'r1',
      cause: { kind: 'save', publication: 2 },
      publication: 2,
      total: 12,
      running: unfinished ? 12 : 0,
      failed: 0,
      unread: 0,
      more_changed: 0,
      changed: [],
      leaderboards: [],
    }),
  ),
];

/** How often each path is asked for from here on. */
function counting() {
  const asked = new Map<string, number>();
  server.events.on('request:start', ({ request }) => {
    const { pathname } = new URL(request.url);
    asked.set(pathname, (asked.get(pathname) ?? 0) + 1);
  });
  return (path: string) => asked.get(path) ?? 0;
}

beforeEach(() => {
  fakeLiveStream();
  server.use(...answers(false));
});
afterEach(() => {
  server.events.removeAllListeners();
  realLiveStream();
});

const PAGES = [
  {
    page: 'a contestant’s submissions',
    at: '/contests/acme/spring/tasks/sum?submission=1',
    reads: [`${CONTEST}/tasks/sum/submissions`, `${CONTEST}/tasks/sum/submissions/1`],
  },
  {
    page: 'a contest’s gradings',
    at: '/orgs/acme/contests/spring/gradings',
    reads: [
      `${CONTEST}/gradings`,
      `${CONTEST}/gradings/queue`,
      `${CONTEST}/gradings/regrades`,
    ],
  },
  {
    page: 'a task’s gradings',
    at: '/orgs/acme/contests/spring/tasks/sum/gradings',
    reads: [`${CONTEST}/tasks/sum/gradings`, `${CONTEST}/tasks/sum/gradings/queue`],
  },
  {
    page: 'a regrade',
    at: '/orgs/acme/contests/spring/tasks/sum/regrades/r1',
    reads: [`${CONTEST}/tasks/sum/regrades/r1`],
  },
];

describe('what the live connection covers', () => {
  withFakeTimers();

  it.each(PAGES)(
    'reads $page again only once it drops, every minute',
    async ({ at, reads }) => {
      const asked = counting();
      renderApp(at);
      await waitFor(() => {
        for (const path of reads) expect(asked(path)).toBeGreaterThan(0);
      });
      openStream();
      await passTime(1_000);
      const first = reads.map(asked);

      await passTime(180_000);
      expect(reads.map(asked)).toEqual(first);

      dropStream();
      await passTime(55_000);
      expect(reads.map(asked)).toEqual(first);
      await passTime(10_000);
      expect(reads.map(asked)).toEqual(first.map((count) => count + 1));
    },
  );

  // Someone who registered after the page opened is not in the stream's
  // audience for some minutes, so no nudge comes.
  it.each(PAGES)(
    'reads $page every 30 seconds while it shows something unfinished, the connection open or not',
    async ({ at, reads }) => {
      server.use(...answers(true));
      const asked = counting();
      renderApp(at);
      await waitFor(() => {
        for (const path of reads) expect(asked(path)).toBeGreaterThan(0);
      });
      openStream();
      await passTime(1_000);
      const first = reads.map(asked);

      await passTime(30_000);
      expect(reads.map(asked)).toEqual(first.map((count) => count + 1));

      server.use(...answers(false));
      await passTime(30_000);
      expect(reads.map(asked)).toEqual(first.map((count) => count + 2));
      await passTime(120_000);
      expect(reads.map(asked)).toEqual(first.map((count) => count + 2));
    },
  );
});

describe('coming back to the window', () => {
  afterEach(() => {
    focusManager.setFocused(undefined);
    vi.useRealTimers();
  });

  it('reads the session again and nothing else', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ['Date'] });
    const asked = counting();
    renderApp('/contests/acme/spring/tasks/sum');
    await screen.findByRole('table', { name: 'Your submissions' });
    openStream();
    const page = `${CONTEST}/tasks/sum/page`;
    const before = { me: asked('/api/v1/me'), page: asked(page) };

    vi.setSystemTime(Date.now() + 5 * 60_000);
    act(() => {
      focusManager.setFocused(false);
      focusManager.setFocused(true);
    });

    await waitFor(() => expect(asked('/api/v1/me')).toBe(before.me + 1));
    expect(asked(page)).toBe(before.page);
  });
});
