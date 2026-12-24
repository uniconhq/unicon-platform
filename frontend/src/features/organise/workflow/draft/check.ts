import { useMemo } from 'react';
import { useDebouncedValue } from '@mantine/hooks';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { toApiError } from '@/api/problem';
import type { Values } from '../../shared/values';
import type { Workflow } from '../model';
import { pinned, placed } from './pins';

/**
 * The server's check of a draft's request as a version would be checked,
 * without writing anything. Each answer is kept, as it doesn't change while
 * the page is open; a call for a request since edited is cancelled.
 */
export function checkQuery(request: Values, paths?: readonly string[]) {
  return {
    queryKey: ['workflow-check', request, paths],
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      const { data } = await apiClient.POST('/api/v1/workflows/check', {
        body: { request, ...(paths === undefined ? {} : { paths: [...paths] }) },
        signal,
      });
      return {
        problems: data?.problems ?? [],
        warnings: data?.warnings ?? [],
        pipes: data?.pipes ?? [],
      };
    },
    staleTime: Infinity,
    retry: false,
  } as const;
}

/**
 * What a version of the draft would be refused for, checked a moment after
 * each change. The last answer stays while the next is awaited, so the
 * problems and their marks do not leave and come back on every edit;
 * `checking` says there is no answer yet for the draft as it is.
 */
export function useCheck(
  values: Values,
  workflow: Workflow,
  paths: readonly string[] | undefined,
) {
  const [settled] = useDebouncedValue(values, 400);
  const check = useQuery({
    ...checkQuery(settled, paths),
    placeholderData: keepPreviousData,
  });
  const checking = settled !== values || check.isPending || check.isPlaceholderData;
  const problems = useMemo(() => check.data?.problems ?? [], [check.data]);
  const failure = check.isError ? toApiError(check.error) : null;
  return {
    status: check.isError ? 'failed' : check.isPending ? 'pending' : 'done',
    checking,
    failure: failure && (failure.detail ?? failure.message),
    problems,
    placed: useMemo(() => placed(problems, workflow), [problems, workflow]),
    warned: placed(check.data?.warnings ?? [], workflow),
    pins: useMemo(() => pinned(problems, workflow), [problems, workflow]),
    // A link's pipes are matched by its place, so an old answer could name the old way round.
    pipes: checking ? [] : (check.data?.pipes ?? []),
  } as const;
}

export type Check = ReturnType<typeof useCheck>;
