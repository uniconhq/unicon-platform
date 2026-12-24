import { describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
import { leaveFor } from '@/lib/leave';
import { inputField, noSubmissions, TASK_API, taskPage } from '@/test/contestant';
import { renderApp } from '@/test/render';
import { FORGEJO, problem, server, sessionList, someone } from '@/test/server';

/**
 * A backend that remembers whether this person's session is still alive. With
 * `held`, the sign-out is answered only once that promise settles, so a test
 * can act while the answer is on its way.
 */
function statefulBackend(options: { logout: () => Response; held?: Promise<void> }) {
  let live = true;
  server.use(
    http.get('/api/v1/me', () =>
      live ? HttpResponse.json(someone) : problem(401, 'unauthenticated'),
    ),
    sessionList,
    http.post('/api/v1/auth/logout', async () => {
      await options.held;
      const answer = options.logout();
      if (answer.status === 204) live = false;
      return answer;
    }),
  );
}

async function signOutFromTheHeader() {
  await userEvent.click(await screen.findByRole('button', { name: 'Account menu' }));
  await userEvent.click(await screen.findByRole('menuitem', { name: 'Sign out' }));
}

describe('signing out', () => {
  it('leaves the guarded page before forgetting who you are', async () => {
    statefulBackend({ logout: () => new HttpResponse(null, { status: 204 }) });
    const { router } = renderApp('/account');

    await signOutFromTheHeader();

    await screen.findAllByRole('link', { name: 'Sign in' });
    expect(router.state.location.pathname).toBe('/');
    expect(vi.mocked(leaveFor)).toHaveBeenCalledExactlyOnceWith(
      `${FORGEJO}/-/sign-out`,
    );
  });

  it('asks first while something is not saved, with the session still alive', async () => {
    let ended = 0;
    statefulBackend({
      logout: () => {
        ended += 1;
        return new HttpResponse(null, { status: 204 });
      },
    });
    server.use(
      http.get(`${TASK_API}/page`, () =>
        HttpResponse.json({
          ...taskPage,
          inputs: [inputField({ id: 'notes', type: 'text', label: 'Notes' })],
        }),
      ),
      noSubmissions,
    );
    const { router } = renderApp('/contests/acme/spring/tasks/sum');
    await userEvent.type(await screen.findByRole('textbox', { name: 'Notes' }), 'mine');

    await signOutFromTheHeader();
    const asked = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    expect(asked).toHaveTextContent('The files and answers of your submission');
    await userEvent.click(within(asked).getByRole('button', { name: 'Stay' }));
    expect(ended).toBe(0);
    expect(screen.getByRole('textbox', { name: 'Notes' })).toHaveValue('mine');

    await signOutFromTheHeader();
    await userEvent.click(
      await screen.findByRole('button', { name: 'Leave without saving' }),
    );
    await waitFor(() => expect(vi.mocked(leaveFor)).toHaveBeenCalledOnce());
    expect(ended).toBe(1);
    expect(router.state.location.pathname).toBe('/');
    expect(screen.queryByRole('dialog', { name: 'Leave without saving?' })).toBeNull();
  });

  it('loads the front page anew when the backend cannot say where Forgejo is', async () => {
    statefulBackend({ logout: () => new HttpResponse(null, { status: 204 }) });
    server.use(
      http.get('/api/v1/auth/forgejo-url', () => problem(503, 'service_unavailable')),
    );
    const { router } = renderApp('/account');

    await signOutFromTheHeader();

    await screen.findAllByRole('link', { name: 'Sign in' });
    expect(router.state.location.pathname).toBe('/');
    expect(vi.mocked(leaveFor)).toHaveBeenCalledExactlyOnceWith('/');
  });

  it('treats an already-dead session as signed out', async () => {
    statefulBackend({ logout: () => problem(401, 'unauthenticated') });
    const { router } = renderApp('/account');

    await signOutFromTheHeader();

    expect(router.state.location.pathname).toBe('/');
  });

  it('keeps you signed in when the sign-out is refused, and keeps the reason up', async () => {
    statefulBackend({ logout: () => problem(503, 'forgejo_unavailable') });
    const { router } = renderApp('/account');

    await signOutFromTheHeader();

    const menu = await screen.findByRole('menu');
    expect(within(menu).getByText('forgejo_unavailable detail')).toBeInTheDocument();
    expect(
      within(menu).getByRole('menuitem', { name: 'Sign out' }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/account');
    expect(screen.getByRole('button', { name: 'Account menu' })).toHaveTextContent(
      'kenny',
    );
    expect(vi.mocked(leaveFor)).not.toHaveBeenCalled();
  });

  it('brings the reason back if the menu was dismissed while the answer was on its way', async () => {
    let answer = () => {};
    const held = new Promise<void>((resolve) => {
      answer = resolve;
    });
    statefulBackend({ logout: () => problem(503, 'forgejo_unavailable'), held });
    renderApp('/account');

    await signOutFromTheHeader();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    answer();

    const menu = await screen.findByRole('menu');
    expect(within(menu).getByText('forgejo_unavailable detail')).toBeInTheDocument();
  });
});
