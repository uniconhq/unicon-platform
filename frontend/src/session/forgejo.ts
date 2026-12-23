import { useQuery, type QueryClient } from '@tanstack/react-query';
import { $api } from '@/api/query';

// Asked of the backend, not built in, so one image fits every deployment.
const forgejoUrlQuery = () =>
  $api.queryOptions('get', '/api/v1/auth/forgejo-url', undefined, {
    staleTime: Infinity,
    // A sign-out waiting on this must not wait out retries.
    retry: false,
  });

export function useForgejoUrl(): string | null {
  return useQuery(forgejoUrlQuery()).data?.url ?? null;
}

export function forgejoPage(
  forgejoUrl: string | null,
  path: string,
): string | undefined {
  return forgejoUrl === null ? undefined : `${forgejoUrl}${path}`;
}

/** Null at once when the backend is down, so a sign-out never waits on it. */
export async function fetchForgejoUrl(
  queryClient: QueryClient,
): Promise<string | null> {
  try {
    return (await queryClient.query(forgejoUrlQuery())).url;
  } catch {
    return null;
  }
}
