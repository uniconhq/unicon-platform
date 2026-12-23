import { useMemo } from 'react';
import { useQueries, type UseQueryResult } from '@tanstack/react-query';
import { $api } from '@/api/query';
import { taskRequestQuery } from '../../shared/place';
import { isRecord, textAt, valueAt } from '../../shared/values';
import { givenValues, type TaskGives } from './model';

export type TasksRead = {
  gives: TaskGives;
  titles: Record<string, string>;
  /** Each task's values' trees, by task, for one whose request read. */
  trees: Record<string, Record<string, unknown>>;
};

/** What every read answered, null for one that failed; null until each has. */
function answersOf<Data>(
  reads: UseQueryResult<Data, unknown>[],
): (Data | null)[] | null {
  if (reads.some((read) => read.isPending)) return null;
  return reads.map((read) => read.data ?? null);
}

/**
 * What each task gives a leaderboard, the values its request names, and
 * which of them give text, from its workflow form; null until every one has
 * been read, so no formula is called unknown meanwhile. A task whose
 * request cannot be read, or whose form does not say which values give
 * text, is null and not checked here, as the server does not check a task it
 * cannot resolve.
 */
export function useTasksRead(
  org: string,
  contest: string,
  tasks: readonly string[],
): TasksRead | null {
  const requests = useQueries({
    queries: tasks.map((task) => ({
      ...taskRequestQuery({ kind: 'task', org, contest, task }),
      retry: false,
    })),
    combine: answersOf,
  });
  const forms = useQueries({
    queries: tasks.map((task) => ({
      ...$api.queryOptions(
        'get',
        '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/workflow-form',
        { params: { path: { org, contest, task } } },
      ),
      retry: false,
    })),
    combine: answersOf,
  });
  return useMemo(() => {
    if (requests === null || forms === null) return null;
    const read = tasks.map((task, index) => ({
      task,
      request: requests[index]?.request,
      texts: forms[index]?.text_values,
    }));
    return {
      gives: Object.fromEntries(
        read.map(({ task, request, texts }) => [
          task,
          request === undefined || texts === undefined
            ? null
            : givenValues(request, new Set(texts)),
        ]),
      ),
      titles: Object.fromEntries(
        read.map(({ task, request }) => [task, textAt(request, ['name']) || task]),
      ),
      trees: Object.fromEntries(
        read.flatMap(({ task, request }) => {
          const values = valueAt(request, ['scoring', 'values']);
          return isRecord(values) ? [[task, values] as const] : [];
        }),
      ),
    };
  }, [requests, forms, tasks]);
}
