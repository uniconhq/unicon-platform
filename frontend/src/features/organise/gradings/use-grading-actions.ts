import { useQueryClient } from '@tanstack/react-query';
import { useChange } from '@/api/change';
import { $api } from '@/api/query';
import type { FeedEntry, Rejudged } from '@/api/schema';

type ContestPath = { org: string; contest: string };

/**
 * A cancel's sentence is read by the contestant unless an earlier result
 * stands. A rejudge asked from the contest's gradings carries the tasks to
 * `choose` from, its `task` empty until one is chosen.
 */
export type Asking =
  | { kind: 'retry'; task: string; entry: FeedEntry }
  | { kind: 'score'; task: string; entry: FeedEntry }
  | { kind: 'cancel'; task: string; entry: FeedEntry; reason: string }
  | {
      kind: 'rejudge';
      task: string;
      title: string;
      choose?: { value: string; label: string }[];
    };

const READS = [
  '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/gradings',
  '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/gradings/queue',
  '/api/v1/orgs/{org}/contests/{contest}/gradings',
  '/api/v1/orgs/{org}/contests/{contest}/gradings/queue',
] as const;

/**
 * Each change makes the reads stale once answered or refused, since a
 * refusal here usually means the grading moved on.
 */
export function useGradingActions(path: ContestPath) {
  const queryClient = useQueryClient();
  const { pending, error, dismiss, run } = useChange();
  const readAgain = {
    onSettled: () =>
      Promise.all(
        READS.map((route) =>
          queryClient.invalidateQueries({ queryKey: ['get', route] }),
        ),
      ),
  };
  const cancel = $api.useMutation(
    'post',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/gradings/{grading}/cancel',
    readAgain,
  );
  const retry = $api.useMutation(
    'post',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/gradings/{grading}/retry',
    readAgain,
  );
  const score = $api.useMutation(
    'post',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/gradings/{grading}/score-again',
    readAgain,
  );
  const rejudge = $api.useMutation(
    'post',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/rejudge',
    readAgain,
  );

  /** What a rejudge did, or null for any other change. */
  const send = async (asking: Asking): Promise<Rejudged | null> => {
    const task = { ...path, task: asking.task };
    if (asking.kind === 'rejudge')
      return rejudge.mutateAsync({ params: { path: task } });
    const params = { path: { ...task, grading: asking.entry.grading.id } };
    if (asking.kind === 'retry') await retry.mutateAsync({ params });
    else if (asking.kind === 'score') await score.mutateAsync({ params });
    else await cancel.mutateAsync({ params, body: { reason: asking.reason.trim() } });
    return null;
  };

  return {
    pending: pending !== null,
    error,
    dismiss,
    run: (asking: Asking) => run(asking.kind, () => send(asking)),
  };
}
