import type { FeedEntry, GradingStatus, Submitter } from '@/api/schema';
import type { RegradeChangeKind } from '@/api/types';

/**
 * A grading that went wrong on Unicon's side (`system_error`), not through
 * anything the submission did.
 */
export const FAILED_WORDS = 'Failed on Unicon’s side';

/**
 * A queued grading is not yet sent to a machine; a dispatched one is sent
 * and waits for a machine to take it.
 */
export const STATUS: Record<GradingStatus, string> = {
  queued: 'Not sent to a machine yet',
  dispatched: 'Sent, waiting for a machine',
  running: 'Running',
  done: 'Done',
  cancelled: 'Cancelled',
  system_error: FAILED_WORDS,
  over_limit: 'Over the limit',
};

const GOING: readonly GradingStatus[] = ['queued', 'dispatched', 'running'];

export function isGoing(entry: FeedEntry): boolean {
  return GOING.includes(entry.grading.status);
}

export const STATUSES = Object.keys(STATUS) as GradingStatus[];

function isStatus(value: string): value is GradingStatus {
  return Object.hasOwn(STATUS, value);
}

const CHANGES: readonly RegradeChangeKind[] = [
  'regraded',
  'new',
  'running',
  'failed',
  'over_limit',
];

function isChange(value: string): value is RegradeChangeKind {
  return (CHANGES as readonly string[]).includes(value);
}

/**
 * Each filter is a search parameter of the page, so a link keeps them.
 * `latest` keeps each submission's latest attempt alone, as the contest
 * page's count of failed gradings counts them; null for every attempt.
 * `regrade` lists one regrade's submissions instead, each once with what it
 * changed, narrowed to one kind by `change`; task, status and latest
 * do not apply with it.
 */
export type Filters = {
  task: string | null;
  contestant: string | null;
  user: string | null;
  status: GradingStatus | null;
  latest: true | null;
  regrade: string | null;
  change: RegradeChangeKind | null;
};

export type FilterKey = keyof Filters;

export function readFilters(search: URLSearchParams): Filters {
  const read = (key: string) => {
    const value = search.get(key)?.trim() ?? '';
    return value === '' ? null : value;
  };
  const status = read('status');
  const change = read('change');
  return {
    task: read('task'),
    contestant: read('contestant'),
    user: read('user'),
    status: status !== null && isStatus(status) ? status : null,
    latest: read('latest') === 'true' ? true : null,
    regrade: read('regrade'),
    change: change !== null && isChange(change) ? change : null,
  };
}

/** The gradings that failed and wait for a retry or for a manager, as the queue's `failed` counts them. */
export const FAILED_SEARCH = 'status=system_error&latest=true';

export function withFilter(
  search: URLSearchParams,
  key: FilterKey,
  value: string,
): URLSearchParams {
  const next = new URLSearchParams(search);
  const trimmed = value.trim();
  if (trimmed === '') next.delete(key);
  else next.set(key, trimmed);
  return next;
}

/** Leaves out the filters not set, and those a regrade's listing does not read. */
export function feedQuery({
  task,
  contestant,
  user,
  status,
  latest,
  regrade,
  change,
}: Filters) {
  const who = {
    ...(contestant !== null && { contestant }),
    ...(user !== null && { user }),
  };
  if (regrade !== null) {
    return { regrade, ...(change !== null && { change }), ...who };
  }
  return {
    ...(task !== null && { task }),
    ...who,
    ...(status !== null && { status }),
    ...(latest !== null && { latest }),
  };
}

/**
 * Whose a submission is: its contestant by name, with the member who made it
 * where that is someone else's name, as in a team: "Red (carol)".
 */
export function submitterOf(by: Submitter): string {
  const contestant = by.contestant_name ?? 'A contestant';
  return by.username === null || by.username === by.contestant_name
    ? contestant
    : `${contestant} (${by.username})`;
}

export function titleOf(task: string, label: string | null): string {
  return label === null ? task : `${label} · ${task}`;
}

/** A grading's name for a screen reader, where several rows read alike. */
export function nameOf(entry: FeedEntry): string {
  const task = entry.label ?? entry.task ?? 'a task';
  const { grading } = entry;
  return `${task} submission ${String(grading.submission_number)} by ${submitterOf(entry.by)}, attempt ${String(grading.attempt)}`;
}

/**
 * A submission's attempts together, the highest first, in the order the feed
 * gives them. A submission is its task, its contestant and its number, since
 * each contestant numbers its own; the time it was made plays no part.
 */
export function bySubmission(
  entries: FeedEntry[],
): { key: string; attempts: FeedEntry[] }[] {
  const groups = new Map<string, FeedEntry[]>();
  for (const entry of entries) {
    const key = `${entry.task ?? ''}\n${entry.by.contestant}\n${String(entry.grading.submission_number)}`;
    groups.set(key, [...(groups.get(key) ?? []), entry]);
  }
  return [...groups].map(([key, attempts]) => ({
    key,
    attempts: [...attempts].sort((a, b) => b.grading.attempt - a.grading.attempt),
  }));
}
