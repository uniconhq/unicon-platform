import { isTransient } from '@/api/problem';
import { $api } from '@/api/query';
import { taskParams, type TaskPlace } from '../shared/place';

const PREPARING_MS = 3_000;

/**
 * How the packages of the task's latest save came along, whoever made it, or
 * null when it had none to prepare: read again until they are ready or
 * refused, which no live event tells.
 */
export function preparationQuery(place: TaskPlace) {
  return $api.queryOptions(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/preparation',
    { params: { path: taskParams(place) } },
    {
      staleTime: 0,
      retry: false,
      refetchInterval: ({ state: { data, error } }) =>
        (error === null ? data?.status === 'preparing' : isTransient(error)) &&
        PREPARING_MS,
    },
  );
}
