import { $api } from '@/api/query';
import type { QueueDepth } from '@/api/schema';
import { readWhile } from '@/lib/unfinished';

const WHILE_WAITING = {
  refetchInterval: ({ state: { data } }: { state: { data?: QueueDepth } }) =>
    readWhile(data !== undefined && data.queued + data.dispatched > 0),
};

/** How many gradings the contest has, how many wait for a machine and how many failed. */
export function useQueue(path: { org: string; contest: string }) {
  return $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/gradings/queue',
    { params: { path } },
    WHILE_WAITING,
  );
}

/** As the contest's, for one task. */
export function useTaskQueue(path: { org: string; contest: string; task: string }) {
  return $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/gradings/queue',
    { params: { path } },
    WHILE_WAITING,
  );
}
