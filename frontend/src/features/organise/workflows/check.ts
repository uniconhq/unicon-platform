import { apiClient } from '@/api/client';
import type { Values } from '../forms/values';

/**
 * The forge's check of a draft's request as a version would be checked,
 * without writing anything: every problem at its path in the request, none
 * when it would make a version, and the pipes its links make. Each answer is
 * kept, as it doesn't change while the page is open; a call for a request
 * since edited is cancelled.
 */
export function checkQuery(request: Values, paths?: readonly string[]) {
  const ordered = paths === undefined ? undefined : [...paths].sort();
  return {
    queryKey: ['workflow-check', request, ordered],
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      const { data } = await apiClient.POST('/api/v1/workflows/check', {
        body: { request, ...(ordered === undefined ? {} : { paths: ordered }) },
        signal,
      });
      return { problems: data?.problems ?? [], pipes: data?.pipes ?? [] };
    },
    staleTime: Infinity,
    retry: false,
  } as const;
}
