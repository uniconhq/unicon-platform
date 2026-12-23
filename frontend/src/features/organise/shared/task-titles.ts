import { useQueries } from '@tanstack/react-query';
import type { TaskStanding } from '@/api/schema';
import { taskRequestQuery } from './place';
import { textAt } from './values';

export const STANDINGS = '/api/v1/orgs/{org}/contests/{contest}/organise/tasks';

/** A task whose request is not read yet, or gives no title, is called by its name. */
export function useTaskTitles(
  org: string,
  contest: string,
  names: string[],
): ReadonlyMap<string, string> {
  const requests = useQueries({
    queries: names.map((task) => ({
      ...taskRequestQuery({ kind: 'task', org, contest, task }),
      retry: false,
    })),
  });
  return new Map(
    names.map((task, at) => {
      const title = textAt(requests[at]?.data?.request, ['name']).trim();
      return [task, title === '' ? task : title];
    }),
  );
}

/** "A · sum". */
export function labelledTitle(
  standing: TaskStanding,
  titles: ReadonlyMap<string, string>,
): string {
  return `${standing.label} · ${titles.get(standing.task.name) ?? standing.task.name}`;
}
