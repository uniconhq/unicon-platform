import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { delay, http, HttpResponse } from 'msw';
import { reloadPage } from '@/lib/leave';
import { renderApp } from '@/test/render';
import {
  gradedSamples,
  inputField,
  submission,
  TASK_API,
  taskPage,
} from '@/test/contestant';
import { comeBackToTab, realLiveStream } from '@/test/live';
import { CONTEST_API, contestSettings, repoFiles, taskList } from '@/test/organiser';
import { problem, server, signedIn, sessionList, someone } from '@/test/server';

const PAGE = '/contests/acme/spring/tasks/sum';

/**
 * A task's page opened for kenny, with an answer typed. `signIn` is what another
 * tab does: from then on the browser is that person, or nobody.
 */
async function answering() {
  let who: { id: number; username: string } | null = { id: 7, username: 'kenny' };
  const sentBy: string[] = [];
  const asSignedIn = (answer: (username: string) => Response) =>
    who === null ? problem(401, 'session_expired') : answer(who.username);
  server.use(
    http.get('/api/v1/me', () =>
      asSignedIn(() =>
        HttpResponse.json({ ...someone, user: { ...someone.user, ...who } }),
      ),
    ),
    http.get(`${TASK_API}/page`, () =>
      HttpResponse.json({
        ...taskPage,
        inputs: [inputField({ id: 'notes', type: 'text', label: 'Notes' })],
      }),
    ),
    http.get(`${TASK_API}/submissions`, () =>
      asSignedIn((username) =>
        HttpResponse.json(username === 'kenny' ? [submission(41, gradedSamples)] : []),
      ),
    ),
    http.post(`${TASK_API}/submissions`, ({ request }) =>
      asSignedIn((by) => {
        if (request.headers.get('X-Unicon-User') !== String(who?.id))
          return problem(409, 'user_changed');
        sentBy.push(by);
        return HttpResponse.json(submission(42, null), { status: 201 });
      }),
    ),
  );
  renderApp(PAGE);
  await screen.findByRole('link', { name: '#41' });
  await userEvent.type(
    await screen.findByRole('textbox', { name: 'Notes' }),
    'my answer',
  );
  return {
    sentBy,
    signIn: (now: typeof who) => {
      who = now;
    },
  };
}

/** The same page, whose submit found the session ended. */
async function endedWhileSubmitting() {
  const page = await answering();
  page.signIn(null);
  await userEvent.click(screen.getByRole('button', { name: 'Submit' }));
  await screen.findByRole('dialog', { name: 'Your session ended' });
  return page;
}

describe('the session-expired modal', () => {
  it('keeps the page it interrupts, and comes back to it', async () => {
    server.use(
      signedIn,
      http.get('/api/v1/me/sessions', async () => {
        await delay(20);
        return problem(401, 'session_expired');
      }),
    );

    const { router } = renderApp('/account');

    const modal = await screen.findByRole('dialog');
    expect(within(modal).getByText('Your session ended')).toBeInTheDocument();
    expect(within(modal).getByRole('link', { name: 'Sign in again' })).toHaveAttribute(
      'href',
      '/api/v1/auth/login?next=%2Faccount',
    );

    expect(router.state.location.pathname).toBe('/account');
    expect(
      screen.getByRole('heading', { name: 'Account', level: 1 }),
    ).toBeInTheDocument();
  });

  it('opens for a 401 on a write, not only on a read', async () => {
    server.use(
      signedIn,
      sessionList,
      http.delete('/api/v1/me/sessions', async () => {
        await delay(20);
        return problem(401, 'session_expired');
      }),
    );

    const { router } = renderApp('/account');
    await screen.findByRole('heading', { name: 'Account', level: 1 });
    await userEvent.click(
      await screen.findByRole('button', { name: 'Sign out everywhere' }),
    );

    const modal = await screen.findByRole('dialog');
    expect(within(modal).getByText('Your session ended')).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/account');
  });

  it('opens for a 401 on the save of a contest’s settings, which stay as typed', async () => {
    server.use(
      signedIn,
      taskList,
      http.put(`${CONTEST_API}/settings`, () => problem(401, 'session_expired')),
      ...contestSettings({ current: { name: 'Spring', state: 'draft' } }).handlers,
      ...repoFiles,
    );
    renderApp('/orgs/acme/contests/spring/settings');
    const form = await screen.findByRole('form', { name: 'Contest settings' });
    const name = within(form).getByLabelText('Name');
    fireEvent.change(name, { target: { value: 'My spring' } });
    await userEvent.click(within(form).getByRole('button', { name: 'Save settings' }));

    expect(
      await screen.findByRole('dialog', { name: 'Your session ended' }),
    ).toBeVisible();
    expect(name).toHaveValue('My spring');
  });

  it('stays shut for a signed-out visitor, whose boot 401 is normal', async () => {
    renderApp('/');

    await screen.findAllByRole('link', { name: 'Sign in' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('signing in again on another tab', () => {
  afterEach(realLiveStream);

  it('opens beside this page, which carries on with what was typed', async () => {
    const { signIn, sentBy } = await endedWhileSubmitting();
    expect(screen.getByRole('link', { name: 'Sign in again' })).toHaveAttribute(
      'target',
      '_blank',
    );

    signIn({ id: 7, username: 'kenny' });
    comeBackToTab();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByRole('textbox', { name: 'Notes' })).toHaveValue('my answer');
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }));
    await screen.findByText('Submitted as #42.');
    expect(sentBy).toEqual(['kenny']);
  });

  it('is still asked for on coming back without having done so', async () => {
    await endedWhileSubmitting();
    comeBackToTab();
    await delay(50);
    expect(screen.getByRole('dialog', { name: 'Your session ended' })).toBeVisible();
  });

  it('says the page was opened for somebody else, keeps nothing of theirs, and offers to reload', async () => {
    const { signIn, sentBy } = await endedWhileSubmitting();
    signIn({ id: 8, username: 'priya' });
    comeBackToTab();

    const told = await screen.findByRole('dialog', {
      name: 'This page was opened for kenny',
    });
    expect(screen.queryByText('Your session ended')).toBeNull();
    expect(screen.queryByRole('textbox', { name: 'Notes', hidden: true })).toBeNull();
    expect(screen.queryByText('#41')).toBeNull();
    await userEvent.click(
      within(told).getByRole('button', { name: 'Reload the page' }),
    );
    expect(vi.mocked(reloadPage)).toHaveBeenCalledOnce();
    expect(sentBy).toEqual([]);
  });

  it('sends nothing as the other person from a page that has not heard of them', async () => {
    const { signIn, sentBy } = await answering();
    signIn({ id: 8, username: 'priya' });
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }));

    expect(
      await screen.findByRole('dialog', { name: 'This page was opened for kenny' }),
    ).toBeVisible();
    expect(sentBy).toEqual([]);
  });

  it('still has to be reloaded once the first person is back, as it dropped what it had', async () => {
    const { signIn } = await answering();
    signIn({ id: 8, username: 'priya' });
    comeBackToTab();
    await screen.findByRole('dialog', { name: 'This page was opened for kenny' });

    signIn({ id: 7, username: 'kenny' });
    comeBackToTab();
    await delay(50);
    expect(screen.getByRole('button', { name: 'Reload the page' })).toBeVisible();
  });
});
