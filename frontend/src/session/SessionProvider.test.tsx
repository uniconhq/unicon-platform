import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import { focusManager } from '@tanstack/react-query';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
import { renderApp } from '@/test/render';
import { server, sessionList, someone } from '@/test/server';
import { passTimeUntil, withFakeTimers } from '@/test/timers';

/**
 * A backend that is broken until the test says otherwise, so "Try again" has
 * something to succeed at. `broken` answers every attempt the retry policy
 * makes.
 */
function meIsBrokenUntilFixed(broken: () => Response) {
  const state = { healthy: false };
  server.use(
    http.get('/api/v1/me', () =>
      state.healthy ? HttpResponse.json(someone) : broken(),
    ),
    sessionList,
  );
  return state;
}

/** Long enough for retry, retry, give up (300ms + 900ms in query-client.ts). */
const RETRIES_DONE = 3_000;

const badGateway = () =>
  new HttpResponse('<html>503 Service Unavailable</html>', {
    status: 503,
    headers: { 'content-type': 'text/html' },
  });

describe('when /me will not answer', () => {
  // The retries wait on the fake clock, which passes them at once.
  withFakeTimers();

  it.each([
    ['a 503 from the proxy', badGateway, 'Unicon did not answer as expected'],
    ['no network at all', () => HttpResponse.error(), 'Cannot reach Unicon'],
  ])('offers a retry rather than a sign-in for %s', async (_case, broken, title) => {
    const backend = meIsBrokenUntilFixed(broken);
    const { router } = renderApp('/account');

    expect(
      await passTimeUntil(() => screen.getByText(title), {
        within: RETRIES_DONE,
      }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/account');

    backend.healthy = true;
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));

    expect(
      await screen.findByRole('heading', { name: 'Account', level: 1 }),
    ).toBeInTheDocument();
  });

  it('keeps the header out of it instead of offering to sign in', async () => {
    meIsBrokenUntilFixed(badGateway);
    renderApp('/account');

    await passTimeUntil(() => screen.getByText('Account unavailable'), {
      within: RETRIES_DONE,
    });
    expect(screen.queryByRole('link', { name: 'Sign in' })).not.toBeInTheDocument();
  });

  it('still reads a 401 as signed out, not as unavailable', async () => {
    const { router } = renderApp('/account');

    await screen.findByRole('link', { name: 'Sign in with Forgejo' });
    expect(router.state.location.pathname).toBe('/login');
    expect(router.state.location.search).toBe('?next=%2Faccount');
  });
});

describe('who is signed in, once known', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('is read again when the window comes back, so roles someone else changed show', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ['Date'] });
    let reads = 0;
    server.use(
      http.get('/api/v1/me', () => {
        reads += 1;
        return HttpResponse.json(someone);
      }),
      sessionList,
    );
    renderApp('/account');
    await screen.findByRole('heading', { name: 'Account', level: 1 });
    const first = reads;

    vi.setSystemTime(Date.now() + 5 * 60_000);
    act(() => {
      focusManager.setFocused(false);
      focusManager.setFocused(true);
    });
    await waitFor(() => expect(reads).toBe(first + 1));
    focusManager.setFocused(undefined);
  });
});
