import { QueryClient } from '@tanstack/react-query';
import { isApiError } from './problem';

/** Built here, not in app.tsx, so tests get the same retry handling. */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: (failureCount, error) => {
          if (failureCount >= 2) return false;
          if (isApiError(error) && error.status >= 400 && error.status < 500)
            return false;
          return true;
        },
        retryDelay: (failureCount) => 300 * 3 ** failureCount,
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
      },
      mutations: { retry: false },
    },
  });
}
