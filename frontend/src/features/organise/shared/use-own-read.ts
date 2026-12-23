import { useQuery, type QueryFunction, type QueryKey } from '@tanstack/react-query';
import { EDITED } from '@/live';

/**
 * What a form edits, read under a key of its own: afresh each time the form
 * opens and after each save, never behind the organiser's back.
 */
export function useOwnRead<T>({
  queryKey,
  queryFn,
}: {
  queryKey: QueryKey;
  queryFn: QueryFunction<T>;
}) {
  return useQuery({
    queryKey: [...queryKey, 'own'],
    queryFn,
    meta: EDITED,
    staleTime: Infinity,
    gcTime: 0,
  });
}
