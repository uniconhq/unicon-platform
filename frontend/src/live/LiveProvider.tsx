import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useDocumentVisibility } from '@mantine/hooks';
import { useQueryClient, type Query, type QueryClient } from '@tanstack/react-query';
import { useSession, useSessionExpired } from '@/session';
import { isEdited } from './edited';

const LIVE_PATH = '/api/v1/live';
const SESSION_PATH = '/api/v1/me';
const GATHER_MS = 300;
/** An organiser hears of every grading in the contest, so a busy page reads them again only this often. */
const GRADING_EVERY_MS = 3_000;
const FALLBACK_MS = 60_000;
const LEADERBOARD_READ = /\/leaderboards(?:\/\{leaderboard\})?$/;
const REOPEN_MS = [5_000, 10_000, 20_000, 40_000, 60_000];
/** A server that restarts drops or resyncs every page at once, so each waits up to this much more. */
const SPREAD_MS = 5_000;

/** The reads each kind of nudge makes stale, by route. */
const STALE: Record<string, (path: string) => boolean> = {
  grading: (path) =>
    (path.includes('/submissions') && !path.endsWith('/files')) ||
    path.endsWith('/gradings') ||
    path.endsWith('/gradings/queue') ||
    path.endsWith('/gradings/regrades') ||
    path.endsWith('/regrades/{regrade}') ||
    path.endsWith('/home') ||
    LEADERBOARD_READ.test(path),
  announcement: (path) => path.includes('/announcements'),
  question: (path) => path.endsWith('/questions'),
  // The task read carries the publication and its checks.
  checks: (path) => /\/tasks\/\{task\}$/.test(path) || path.endsWith('/publications'),
  // A release or take-back changes what a submission shows with no grading,
  // and the release the task's page carries.
  results: (path) =>
    (path.includes('/submissions') && !path.endsWith('/files')) ||
    path.endsWith('/home') ||
    /\/tasks\/\{task\}\/page$/.test(path) ||
    LEADERBOARD_READ.test(path),
};

/** Sent to everyone in a contest at once, so each page waits up to this much more. */
const WHOLE_CONTEST = new Set(['results', 'announcement']);
const WHOLE_CONTEST_SPREAD_MS = 3_000;

function covered(query: Query, kinds: string[]): boolean {
  const path = readAt(query);
  return path !== null && kinds.some((kind) => STALE[kind]?.(path));
}

/** A read already on its way is left to finish, so a busy page still gets its answers. */
function refetch(client: QueryClient, predicate: (query: Query) => boolean) {
  void client.invalidateQueries({ predicate }, { cancelRefetch: false });
}

function readAt(query: Query): string | null {
  const path = query.queryKey[1];
  return typeof path === 'string' ? path : null;
}

/**
 * Open only while the tab is in front: browsers allow few connections per host.
 * A reopen or `resync` refetches all but `EDITED` reads, as nudges may be missed.
 * A refused stream is reopened after a growing wait, and the session re-read.
 * A read on its way when a nudge comes may miss it, so it is made once more after.
 * While it is not open, what it covers is read again every minute instead;
 * announcements always are, as a connection can go silent without closing.
 */
export function LiveProvider({ children }: { children: ReactNode }) {
  const session = useSession();
  const client = useQueryClient();
  const visible = useDocumentVisibility() === 'visible';
  const [connected, setConnected] = useState(false);
  /** The stream was not open for a while, so a nudge may have been missed. */
  const missed = useRef(false);
  // An ended session still reads as signed in under the modal.
  const ended = useSessionExpired();
  const signedIn = session.status === 'signed-in' && !ended;

  useEffect(() => {
    if (!signedIn || !visible || typeof EventSource === 'undefined') return undefined;
    let source: EventSource | null = null;
    let reopen: ReturnType<typeof setTimeout> | undefined;
    let catchUp: ReturnType<typeof setTimeout> | undefined;
    /** The stream was dropped, not closed here as the tab went behind. */
    let dropped = false;
    let refused = 0;
    /** Each kind nudged of lately, gathering more of the same. */
    const gathering = new Map<string, ReturnType<typeof setTimeout>>();
    let gradingsReadAt = 0;

    /** The reads on their way when what they cover changed. */
    const onTheirWay = new Set<Query>();
    const forget = client.getQueryCache().subscribe((event) => {
      const query = event.query as Query;
      if (query.state.fetchStatus === 'idle' && onTheirWay.delete(query))
        refetch(client, (found) => found === query);
    });
    const readAgain = (predicate: (query: Query) => boolean) => {
      for (const query of client.getQueryCache().findAll({ predicate }))
        if (query.state.fetchStatus !== 'idle') onTheirWay.add(query);
      refetch(client, predicate);
    };
    const readAll = () => readAgain((query) => !isEdited(query));
    const readAllSoon = () => {
      catchUp ??= setTimeout(() => {
        catchUp = undefined;
        readAll();
      }, Math.random() * SPREAD_MS);
    };

    const nudged = (kind: string) => {
      if (gathering.has(kind)) return;
      const spread = WHOLE_CONTEST.has(kind)
        ? Math.random() * WHOLE_CONTEST_SPREAD_MS
        : 0;
      const wait =
        kind === 'grading'
          ? Math.max(GATHER_MS, gradingsReadAt + GRADING_EVERY_MS - Date.now())
          : GATHER_MS;
      const flush = () => {
        gathering.delete(kind);
        if (kind === 'grading') gradingsReadAt = Date.now();
        readAgain((query) => covered(query, [kind]));
      };
      gathering.set(kind, setTimeout(flush, wait + spread));
    };

    const open = () => {
      const next = new EventSource(LIVE_PATH);
      source = next;
      next.onopen = () => {
        refused = 0;
        setConnected(true);
        if (dropped) readAllSoon();
        else if (missed.current) readAll();
        missed.current = false;
        dropped = false;
      };
      next.onerror = () => {
        clearTimeout(catchUp);
        catchUp = undefined;
        missed.current = true;
        dropped = true;
        setConnected(false);
        if (next.readyState !== EventSource.CLOSED) return;
        const wait = REOPEN_MS[Math.min(refused, REOPEN_MS.length - 1)] ?? 0;
        refused += 1;
        reopen = setTimeout(
          () => {
            refetch(client, (query) => readAt(query) === SESSION_PATH);
            open();
          },
          wait + Math.random() * SPREAD_MS,
        );
      };
      for (const kind of Object.keys(STALE)) {
        next.addEventListener(kind, () => nudged(kind));
      }
      next.addEventListener('resync', readAllSoon);
    };

    open();
    return () => {
      clearTimeout(reopen);
      for (const timer of gathering.values()) clearTimeout(timer);
      clearTimeout(catchUp);
      forget();
      source?.close();
      missed.current = true;
      setConnected(false);
    };
  }, [signedIn, visible, client]);

  useEffect(() => {
    if (!signedIn || !visible) return undefined;
    const kinds = connected ? ['announcement'] : Object.keys(STALE);
    const fallback = setInterval(
      () => refetch(client, (query) => covered(query, kinds)),
      FALLBACK_MS,
    );
    return () => clearInterval(fallback);
  }, [signedIn, visible, connected, client]);

  return children;
}
