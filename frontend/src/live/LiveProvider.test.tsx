import { act, render } from '@testing-library/react';
import { QueryClient, QueryClientProvider, QueryObserver } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  armSessionExpiry,
  reportUnauthenticated,
  resetSessionExpiry,
} from '@/session/expired';
import { EDITED } from './edited';
import { LiveProvider } from './LiveProvider';

vi.mock('@/session', async () => ({
  useSession: () => ({ status: 'signed-in' }),
  useSessionExpired: (await import('@/session/expired')).useSessionExpired,
}));

class FakeSource {
  static readonly CONNECTING = 0;
  static readonly CLOSED = 2;
  static last: FakeSource | null = null;
  readyState = FakeSource.CONNECTING;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor() {
    FakeSource.last = this;
  }

  readonly listeners = new Map<string, () => void>();

  addEventListener(kind: string, listener: () => void) {
    this.listeners.set(kind, listener);
  }

  close() {
    this.readyState = FakeSource.CLOSED;
  }
}

function renderProvider(client = new QueryClient()) {
  render(
    <QueryClientProvider client={client}>
      <LiveProvider>{null}</LiveProvider>
    </QueryClientProvider>,
  );
}

describe('the live stream', () => {
  beforeEach(() => {
    vi.stubGlobal('EventSource', FakeSource);
    vi.spyOn(Math, 'random').mockReturnValue(0);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    FakeSource.last = null;
  });

  it('closes the stream and opens none again once the session has ended', () => {
    vi.useFakeTimers();
    try {
      armSessionExpiry(true);
      renderProvider();
      const first = FakeSource.last;
      act(() => {
        if (first) first.readyState = FakeSource.CLOSED;
        first?.onerror?.();
      });

      act(() => reportUnauthenticated());
      act(() => {
        vi.advanceTimersByTime(120_000);
      });

      expect(FakeSource.last).toBe(first);
    } finally {
      vi.useRealTimers();
      resetSessionExpiry();
    }
  });

  it('opens a stream that was turned away again after five seconds', () => {
    vi.useFakeTimers();
    try {
      renderProvider();
      const first = FakeSource.last;
      act(() => {
        if (first) first.readyState = FakeSource.CLOSED;
        first?.onerror?.();
      });

      act(() => {
        vi.advanceTimersByTime(4_999);
      });
      expect(FakeSource.last).toBe(first);
      act(() => {
        vi.advanceTimersByTime(1);
      });
      expect(FakeSource.last).not.toBe(first);
    } finally {
      vi.useRealTimers();
    }
  });

  it('waits longer each time it is turned away, up to a minute, and afresh once it opened', () => {
    vi.useFakeTimers();
    try {
      renderProvider();
      const turnAway = () =>
        act(() => {
          if (FakeSource.last) FakeSource.last.readyState = FakeSource.CLOSED;
          FakeSource.last?.onerror?.();
        });
      const waited = () => {
        const turned = FakeSource.last;
        let seconds = 0;
        while (FakeSource.last === turned && seconds < 120) {
          act(() => void vi.advanceTimersByTime(1_000));
          seconds += 1;
        }
        return seconds;
      };
      const waits = Array.from({ length: 6 }, () => {
        turnAway();
        return waited();
      });
      expect(waits).toEqual([5, 10, 20, 40, 60, 60]);

      act(() => FakeSource.last?.onopen?.());
      turnAway();
      expect(waited()).toBe(5);
    } finally {
      vi.useRealTimers();
    }
  });

  it('reads everything again once a stream that was turned away at first opens', () => {
    vi.useFakeTimers();
    try {
      const client = new QueryClient();
      const read = ['get', '/api/v1/orgs/{org}/contests/{contest}/gradings'];
      client.setQueryData(read, []);
      renderProvider(client);
      act(() => {
        if (FakeSource.last) FakeSource.last.readyState = FakeSource.CLOSED;
        FakeSource.last?.onerror?.();
        vi.advanceTimersByTime(5_000);
      });
      expect(client.getQueryState(read)?.isInvalidated).toBe(false);

      act(() => {
        FakeSource.last?.onopen?.();
        vi.advanceTimersByTime(0);
      });

      expect(client.getQueryState(read)?.isInvalidated).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });

  it('marks stale, after a moment, the reads each kind of nudge names, and every read on resync', () => {
    vi.useFakeTimers();
    try {
      const client = new QueryClient();
      // Keys use the route templates from openapi.json.
      const org = '/api/v1/orgs/{org}';
      const contest = `${org}/contests/{contest}`;
      const task = `${contest}/tasks/{task}`;
      const graded = [
        `${task}/submissions`,
        `${task}/submissions/{number}`,
        `${task}/organise/submissions/{number}`,
        `${task}/gradings`,
        `${contest}/gradings`,
        `${contest}/gradings/queue`,
        `${contest}/gradings/regrades`,
        `${contest}/home`,
        `${contest}/leaderboards`,
        `${contest}/leaderboards/{leaderboard}`,
        `${task}/regrades/{regrade}`,
      ];
      const announced = [
        `${contest}/announcements`,
        `${contest}/home/announcements`,
        `${task}/announcements`,
        `${task}/page/announcements`,
      ];
      const asked = [
        `${contest}/questions`,
        `${contest}/organise/questions`,
        `${org}/questions`,
      ];
      const checked = [`${task}`, `${task}/publications`];
      const untouched = [
        `${task}/submissions/{number}/files`,
        `${task}/page`,
        '/api/v1/me',
      ];
      const reads = [...graded, ...announced, ...asked, ...checked, ...untouched];
      for (const path of reads) client.setQueryData(['get', path], {});
      const stale = () =>
        reads.filter((path) => client.getQueryState(['get', path])?.isInvalidated);
      renderProvider(client);
      const source = FakeSource.last;
      act(() => source?.onopen?.());

      act(() => source?.listeners.get('grading')?.());
      expect(stale()).toEqual([]);
      act(() => {
        vi.advanceTimersByTime(300);
      });
      expect(stale()).toEqual(graded);

      act(() => {
        source?.listeners.get('announcement')?.();
        vi.advanceTimersByTime(300);
      });
      expect(stale()).toEqual([...graded, ...announced]);

      act(() => {
        source?.listeners.get('question')?.();
        vi.advanceTimersByTime(300);
      });
      expect(stale()).toEqual([...graded, ...announced, ...asked]);

      act(() => {
        source?.listeners.get('checks')?.();
        vi.advanceTimersByTime(300);
      });
      expect(stale()).toEqual([...graded, ...announced, ...asked, ...checked]);

      act(() => {
        source?.listeners.get('resync')?.();
        vi.advanceTimersByTime(0);
      });
      expect(stale()).toEqual(reads);
    } finally {
      vi.useRealTimers();
    }
  });

  it('reads gradings again every three seconds while they keep coming, and at once after a lull', async () => {
    vi.useFakeTimers();
    try {
      const client = new QueryClient();
      const read = vi.fn(() => Promise.resolve([]));
      const leave = new QueryObserver(client, {
        queryKey: ['get', '/api/v1/orgs/{org}/contests/{contest}/gradings'],
        queryFn: read,
      }).subscribe(() => {});
      renderProvider(client);
      act(() => FakeSource.last?.onopen?.());
      const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
      const graded = () => act(() => FakeSource.last?.listeners.get('grading')?.());
      await pass(0);
      read.mockClear();

      for (let passed = 0; passed < 6_000; passed += 50) {
        graded();
        await pass(50);
      }
      expect(read).toHaveBeenCalledTimes(2);
      await pass(3_000);
      expect(read).toHaveBeenCalledTimes(3);

      await pass(3_000);
      graded();
      await pass(300);
      expect(read).toHaveBeenCalledTimes(4);
      leave();
    } finally {
      vi.useRealTimers();
    }
  });

  it('reads a submission again when results are released or taken back', () => {
    vi.useFakeTimers();
    try {
      const client = new QueryClient();
      const contest = '/api/v1/orgs/{org}/contests/{contest}';
      const task = `${contest}/tasks/{task}`;
      const released = [
        `${task}/submissions`,
        `${task}/submissions/{number}`,
        `${task}/organise/submissions/{number}`,
        `${contest}/home`,
        `${contest}/leaderboards`,
        `${contest}/leaderboards/{leaderboard}`,
        `${task}/page`,
      ];
      const left = [
        `${task}/submissions/{number}/files`,
        `${task}/gradings`,
        `${contest}/gradings/queue`,
      ];
      for (const path of [...released, ...left]) {
        client.setQueryData(['get', path], {});
      }
      renderProvider(client);
      const source = FakeSource.last;
      act(() => source?.onopen?.());
      act(() => {
        source?.listeners.get('results')?.();
        vi.advanceTimersByTime(300);
      });
      const stale = (paths: string[]) =>
        paths.filter((path) => client.getQueryState(['get', path])?.isInvalidated);
      expect(stale(released)).toEqual(released);
      expect(stale(left)).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('marks stale, on any nudge, none of the reads a form or an editor edits from', () => {
    vi.useFakeTimers();
    try {
      const client = new QueryClient();
      const contest = '/api/v1/orgs/{org}/contests/{contest}';
      const task = `${contest}/tasks/{task}`;
      const edited = [
        ['get', `${contest}/files/{path}`, 'own'],
        ['get', `${task}/files/{path}`, 'own'],
        ['get', `${task}/files/{path}`, 'editor'],
        ['get', `${task}/workflow-form`, 'build'],
        ['get', `${task}/tree`, 'build'],
      ];
      for (const key of edited) {
        client.getQueryCache().build(client, { queryKey: key, meta: EDITED });
        client.setQueryData(key, {});
      }
      renderProvider(client);
      const source = FakeSource.last;
      act(() => source?.onopen?.());

      act(() => {
        for (const kind of [
          'grading',
          'announcement',
          'question',
          'checks',
          'results',
        ]) {
          source?.listeners.get(kind)?.();
        }
        vi.advanceTimersByTime(300);
      });

      expect(edited.filter((key) => client.getQueryState(key)?.isInvalidated)).toEqual(
        [],
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it('passes over, on resync and when it opens again, the reads a form or an editor edits from', () => {
    const client = new QueryClient();
    const edited = ['get', '/api/v1/orgs/{org}/contests/{contest}/files/{path}', 'own'];
    const shown = ['get', '/api/v1/orgs/{org}/contests/{contest}/home'];
    client.getQueryCache().build(client, { queryKey: edited, meta: EDITED });
    client.setQueryData(edited, {});
    client.setQueryData(shown, {});
    const invalidated = (key: unknown[]) =>
      client.getQueryState(key)?.isInvalidated ?? false;
    renderProvider(client);
    const first = FakeSource.last;
    act(() => first?.onopen?.());

    vi.useFakeTimers();
    try {
      act(() => {
        first?.listeners.get('resync')?.();
        vi.advanceTimersByTime(0);
      });
      expect(invalidated(shown)).toBe(true);
      expect(invalidated(edited)).toBe(false);

      client.setQueryData(shown, {});
      act(() => {
        if (first) first.readyState = FakeSource.CLOSED;
        first?.onerror?.();
        vi.advanceTimersByTime(5_000);
      });
      act(() => {
        FakeSource.last?.onopen?.();
        vi.advanceTimersByTime(0);
      });
      expect(invalidated(shown)).toBe(true);
      expect(invalidated(edited)).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it('spreads the reopening, and the reads that follow, over five more seconds', () => {
    vi.useFakeTimers();
    vi.mocked(Math.random).mockReturnValue(0.5);
    try {
      const client = new QueryClient();
      const home = ['get', '/api/v1/orgs/{org}/contests/{contest}/home'];
      const session = ['get', '/api/v1/me'];
      const stale = (key: string[]) => client.getQueryState(key)?.isInvalidated;
      client.setQueryData(home, {});
      client.setQueryData(session, {});
      renderProvider(client);
      const first = FakeSource.last;
      act(() => {
        if (first) first.readyState = FakeSource.CLOSED;
        first?.onerror?.();
        vi.advanceTimersByTime(7_499);
      });
      expect(FakeSource.last).toBe(first);
      expect(stale(session)).toBe(false);
      act(() => {
        vi.advanceTimersByTime(1);
      });
      expect(FakeSource.last).not.toBe(first);
      expect(stale(session)).toBe(true);

      act(() => {
        FakeSource.last?.onopen?.();
        vi.advanceTimersByTime(2_499);
      });
      expect(stale(home)).toBe(false);
      act(() => {
        vi.advanceTimersByTime(1);
      });
      expect(stale(home)).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });

  it('spreads the reads a resync asks for, which every page is told at once', () => {
    vi.useFakeTimers();
    vi.mocked(Math.random).mockReturnValue(0.5);
    try {
      const client = new QueryClient();
      const home = ['get', '/api/v1/orgs/{org}/contests/{contest}/home'];
      const stale = () => client.getQueryState(home)?.isInvalidated;
      client.setQueryData(home, {});
      renderProvider(client);
      act(() => FakeSource.last?.onopen?.());

      act(() => {
        FakeSource.last?.listeners.get('resync')?.();
        vi.advanceTimersByTime(2_499);
      });
      expect(stale()).toBe(false);
      act(() => {
        vi.advanceTimersByTime(1);
      });
      expect(stale()).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });

  it('spreads the reads after what every page is told at once, and reads a grading at once', () => {
    vi.useFakeTimers();
    vi.mocked(Math.random).mockReturnValue(0.5);
    try {
      const client = new QueryClient();
      const contest = '/api/v1/orgs/{org}/contests/{contest}';
      const page = ['get', `${contest}/tasks/{task}/page`];
      const posted = ['get', `${contest}/home/announcements`];
      const graded = ['get', `${contest}/gradings`];
      for (const key of [page, posted, graded]) client.setQueryData(key, {});
      const stale = () =>
        [page, posted, graded].map((key) => client.getQueryState(key)?.isInvalidated);
      renderProvider(client);
      const source = FakeSource.last;
      act(() => source?.onopen?.());

      act(() => {
        for (const kind of ['results', 'announcement', 'grading'])
          source?.listeners.get(kind)?.();
        vi.advanceTimersByTime(300);
      });
      expect(stale()).toEqual([false, false, true]);
      act(() => {
        vi.advanceTimersByTime(1_499);
      });
      expect(stale()).toEqual([false, false, true]);
      act(() => {
        vi.advanceTimersByTime(1);
      });
      expect(stale()).toEqual([true, true, true]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('reads everything at once when the person comes back to the tab', () => {
    vi.mocked(Math.random).mockReturnValue(0.5);
    const client = new QueryClient();
    const home = ['get', '/api/v1/orgs/{org}/contests/{contest}/home'];
    client.setQueryData(home, {});
    const visibility = vi.spyOn(document, 'visibilityState', 'get');
    renderProvider(client);
    act(() => FakeSource.last?.onopen?.());
    visibility.mockReturnValue('hidden');
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'));
    });
    visibility.mockReturnValue('visible');
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'));
    });

    act(() => FakeSource.last?.onopen?.());

    expect(client.getQueryState(home)?.isInvalidated).toBe(true);
  });

  describe('a nudge that comes while what it covers is being read', () => {
    /** The questions on a page, each read of it answered after a second with how many came before. */
    function reading(client: QueryClient) {
      const reads = { started: 0, cancelled: 0 };
      const observer = new QueryObserver(client, {
        queryKey: ['get', '/api/v1/orgs/{org}/contests/{contest}/questions'],
        queryFn: ({ signal }) => {
          reads.started += 1;
          const answer = reads.started;
          signal.addEventListener('abort', () => (reads.cancelled += 1));
          return new Promise<number>((resolve) =>
            setTimeout(() => resolve(answer), 1_000),
          );
        },
        retry: false,
      });
      const leave = observer.subscribe(() => undefined);
      return { reads, leave, shown: () => observer.getCurrentResult().data };
    }

    async function pass(ms: number) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(ms);
      });
    }

    beforeEach(() => {
      vi.useFakeTimers();
    });
    afterEach(() => {
      vi.useRealTimers();
    });

    it('has it read once more after that read, however many came', async () => {
      const client = new QueryClient();
      const { reads, leave, shown } = reading(client);
      renderProvider(client);
      act(() => FakeSource.last?.onopen?.());

      act(() => FakeSource.last?.listeners.get('question')?.());
      await pass(400);
      act(() => FakeSource.last?.listeners.get('question')?.());
      await pass(400);
      expect(reads.started).toBe(1);

      await pass(5_000);
      expect(shown()).toBe(2);
      expect(reads).toEqual({ started: 2, cancelled: 0 });
      leave();
    });

    it('never keeps a read from finishing, nudged all the time', async () => {
      const client = new QueryClient();
      const { reads, leave, shown } = reading(client);
      renderProvider(client);
      act(() => FakeSource.last?.onopen?.());

      for (let passed = 0; passed < 5_000; passed += 200) {
        act(() => FakeSource.last?.listeners.get('question')?.());
        await pass(200);
      }

      expect(shown()).toBeGreaterThanOrEqual(4);
      expect(reads.cancelled).toBe(0);
      expect(reads.started).toBeLessThanOrEqual(6);
      leave();
    });
  });
});
