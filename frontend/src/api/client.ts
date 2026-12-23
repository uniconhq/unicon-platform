import createFetchClient, { type Middleware } from 'openapi-fetch';
import type { paths } from './schema';
import { apiErrorFromResponse, apiErrorFromTransportFailure } from './problem';
import { serverClockMiddleware } from './server-clock';

// Same origin as the API. The full origin, not '', because Node's fetch refuses relative URLs.
const baseUrl = typeof window === 'undefined' ? '' : window.location.origin;

/**
 * Whom the page was opened for. Two people may share a browser, whose cookie is
 * of whoever signed in last, so each change says whose page it comes from and
 * the server refuses one sent as somebody else.
 */
let opened: {
  user: number;
  onUserChanged: () => void;
  onSessionEnded: () => void;
} | null = null;

export function setOpenedFor(now: typeof opened): void {
  opened = now;
}

const openedForMiddleware: Middleware = {
  onRequest({ request }) {
    if (request.method !== 'GET' && opened !== null)
      request.headers.set('X-Unicon-User', String(opened.user));
    return request;
  },
};

// Every failure becomes an ApiError, even a proxy's HTML page.
const problemMiddleware: Middleware = {
  async onResponse({ response }) {
    if (response.ok) return response;
    const error = await apiErrorFromResponse(response);
    if (error.code === 'user_changed') opened?.onUserChanged();
    if (error.status === 401) opened?.onSessionEnded();
    throw error;
  },
  onError({ error }) {
    return apiErrorFromTransportFailure(error);
  },
};

export const apiClient = createFetchClient<paths>({
  baseUrl,
  credentials: 'same-origin',
  fetch: (request) => globalThis.fetch(request),
});

apiClient.use(serverClockMiddleware);
apiClient.use(openedForMiddleware);
apiClient.use(problemMiddleware);
