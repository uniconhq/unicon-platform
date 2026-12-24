import { describe, expect, it, onTestFinished, vi } from 'vitest';
import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
import type { Blocker, TaskStanding } from '@/api/schema';
import { formatDateTime } from '@/lib/time';
import { renderApp } from '@/test/render';
import { problem, server, signedIn, signedInAs } from '@/test/server';
import { CONTEST_API, contestSettings, repoFiles, standings } from '@/test/organiser';

const CONTEST = '/orgs/acme/contests/spring';
const SETTINGS = `${CONTEST_API}/settings`;

/** Both tasks published without problems. */
const ready: TaskStanding[] = standings.map((standing) => ({
  ...standing,
  state: { ...standing.state, draft: false, errors: [] },
}));

/** What keeps the draft from opening, as the server says it. */
const OPENING: Blocker[] = [
  {
    text: "race is not one of this contest's tasks. Remove it here, or make a task called race first.",
    task: null,
    card: null,
  },
  {
    text: 'The contest has no tasks yet, so contestants would find nothing in it. Add one from its Tasks card.',
    task: null,
    card: 'tasks',
  },
  {
    text: 'The contest has no way in, so nobody could register. Add one from its How people enter card.',
    task: null,
    card: 'entry',
  },
  { text: 'A · sort: it is not published yet.', task: 'sort', card: null },
  {
    text: 'B · sum: its statement is not written yet.',
    task: 'sum',
    card: 'statement',
  },
];

/**
 * The settings as given, with `opening` keeping a draft from opening, and
 * each save taken; each save's body.
 */
function settingsAt(values: Record<string, unknown>, opening: Blocker[] = []) {
  const backend = contestSettings({ current: values, opening });
  server.use(...backend.handlers);
  return backend.sent;
}

const DRAFT = {
  name: 'Spring',
  start: '2030-10-01T09:00:00Z',
  end: '2030-10-15T09:00:00Z',
  state: 'draft',
  visibility: 'signed-in',
  leaderboards: [
    { key: 'standings', title: 'Standings', audience: { who: 'contestants' } },
  ],
  tasks: [{ id: 'sort' }, { id: 'sum' }],
};

async function status(): Promise<HTMLElement> {
  return screen.findByRole('region', { name: 'Status' });
}

describe("the contest's status", () => {
  it('lists what the server says keeps a draft from opening, each linking to where it is fixed, and greys Open with it', async () => {
    server.use(signedIn, ...repoFiles);
    settingsAt(DRAFT, OPENING);
    renderApp(CONTEST);

    const card = await status();
    const list = await within(card).findByRole('list', { name: 'Before it opens' });
    expect(within(card).queryByText('Draft')).toBeNull();
    expect(
      within(list)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(OPENING.map((blocker) => `✗${blocker.text}`));
    expect(within(list).getByRole('link', { name: /A · sort/ })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/tasks/sort',
    );
    expect(within(list).getByRole('link', { name: /B · sum/ })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/tasks/sum?card=statement',
    );
    expect(within(list).getByRole('link', { name: /^race/ })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/settings',
    );
    expect(within(list).getByRole('link', { name: /no tasks yet/ })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring?part=tasks',
    );
    expect(within(list).getByRole('link', { name: /no way in/ })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/entry',
    );
    const open = within(card).getByRole('button', { name: 'Open the contest' });
    expect(open).toBeDisabled();
    expect(open).toHaveAttribute(
      'title',
      OPENING.map((blocker) => blocker.text).join(' '),
    );
  });

  it('says nothing keeps a draft from opening once the server says so', async () => {
    server.use(signedIn, ...repoFiles);
    settingsAt(DRAFT);
    renderApp(CONTEST);

    const card = await status();
    expect(
      await within(card).findByText('Nothing keeps it from opening.'),
    ).toBeVisible();
    expect(within(card).queryByRole('list', { name: 'Before it opens' })).toBeNull();
    expect(
      within(card).getByRole('button', { name: 'Open the contest' }),
    ).toBeEnabled();
  });

  it('lets a question asked about one contest go as another is opened', async () => {
    server.use(signedIn, ...repoFiles);
    const sent = settingsAt(DRAFT);
    const { router } = renderApp(CONTEST);
    await userEvent.click(
      await within(await status()).findByRole('button', { name: 'Open the contest' }),
    );
    await screen.findByRole('dialog', { name: 'Open the contest?' });

    await act(() => router.navigate('/orgs/acme/contests/autumn'));

    await screen.findByRole('heading', { name: 'autumn', level: 1, hidden: true });
    expect(screen.queryByRole('dialog', { name: 'Open the contest?' })).toBeNull();
    expect(sent).toEqual([]);
  });

  it('opens the contest after saying what will happen', async () => {
    server.use(
      signedIn,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, () => HttpResponse.json(ready)),
    );
    const sent = settingsAt(DRAFT);
    const user = userEvent.setup();
    renderApp(CONTEST);

    const card = await status();
    const open = await within(card).findByRole('button', { name: 'Open the contest' });
    await waitFor(() => expect(open).toBeEnabled());
    await user.click(open);
    const dialog = await screen.findByRole('dialog', { name: 'Open the contest?' });
    expect(dialog).toHaveTextContent('Anyone signed in can see it.');
    expect(dialog).toHaveTextContent('Registration opens now.');
    expect(dialog).toHaveTextContent(
      `It starts ${formatDateTime('2030-10-01T09:00:00Z')}.`,
    );
    await user.click(within(dialog).getByRole('button', { name: 'Open the contest' }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.values).toEqual({ ...DRAFT, state: 'published' });
    expect(sent[0]?.token).toBe('token-1');
    expect(
      await within(card).findByRole('button', { name: 'Back to draft' }),
    ).toBeVisible();
  });

  it('takes a live contest back to draft, saying nothing of draft until asked', async () => {
    server.use(
      signedIn,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, () => HttpResponse.json(ready)),
    );
    const sent = settingsAt({ ...DRAFT, state: 'published' });
    const user = userEvent.setup();
    renderApp(CONTEST);

    const card = await status();
    const back = await within(card).findByRole('button', { name: 'Back to draft' });
    expect(card).not.toHaveTextContent(/Live|starts|no longer/);
    await user.click(back);
    const dialog = await screen.findByRole('dialog', {
      name: 'Put the contest back to draft?',
    });
    expect(dialog).toHaveTextContent(
      'Once the contest starts, it can no longer go back to draft.',
    );
    await user.click(within(dialog).getByRole('button', { name: 'Back to draft' }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.values['state']).toBe('draft');
  });

  it('offers a started contest Back to draft too, and says why not when the server refuses', async () => {
    server.use(
      signedIn,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, () => HttpResponse.json(ready)),
    );
    settingsAt({
      name: 'Spring',
      start: '2026-09-01T09:00:00Z',
      end: '2030-09-02T09:00:00Z',
      state: 'published',
      visibility: 'signed-in',
    });
    server.use(
      http.put(SETTINGS, () =>
        problem(422, 'invalid_definition', {
          errors: [
            {
              path: ['state'],
              message: 'The contest has started, so it can no longer go back to draft.',
            },
          ],
        }),
      ),
    );
    const user = userEvent.setup();
    renderApp(CONTEST);

    const card = await status();
    const back = await within(card).findByRole('button', { name: 'Back to draft' });
    expect(card).not.toHaveTextContent(/can no longer go back to draft/);
    await user.click(back);
    const dialog = await screen.findByRole('dialog', {
      name: 'Put the contest back to draft?',
    });
    await user.click(within(dialog).getByRole('button', { name: 'Back to draft' }));

    // The refusal is about this card's own setting: said on its own, here.
    const alert = await within(card).findByRole('alert');
    expect(alert).toHaveTextContent(
      /^The contest has started, so it can no longer go back to draft\.$/,
    );
  });

  it('archives a contest that has ended, asked first', async () => {
    server.use(
      signedIn,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, () => HttpResponse.json(ready)),
    );
    const sent = settingsAt({
      name: 'Spring',
      start: '2026-09-01T09:00:00Z',
      end: '2026-09-02T09:00:00Z',
      state: 'published',
      visibility: 'everyone',
    });
    const user = userEvent.setup();
    renderApp(CONTEST);

    const card = await status();
    await user.click(await within(card).findByRole('button', { name: 'Archive' }));
    const dialog = await screen.findByRole('dialog', { name: 'Archive the contest?' });
    expect(dialog).toHaveTextContent(
      'To undo it, open the contest’s Settings page, press Every change, and restore the settings as they were before.',
    );
    await user.click(within(dialog).getByRole('button', { name: 'Archive' }));

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.values['state']).toBe('archived');
  });

  it('offers Archive as the contest ends', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: Date.parse('2026-09-12T10:00:00Z') });
    onTestFinished(() => void vi.useRealTimers());
    server.use(signedIn, ...repoFiles);
    settingsAt({
      ...DRAFT,
      start: '2026-09-01T09:00:00Z',
      end: '2026-09-12T10:30:00Z',
      state: 'published',
    });
    renderApp(CONTEST);

    const card = await status();
    expect(
      await within(card).findByRole('button', { name: 'Back to draft' }),
    ).toBeVisible();
    vi.setSystemTime(Date.parse('2026-09-12T10:30:00Z'));
    expect(await within(card).findByRole('button', { name: 'Archive' })).toBeVisible();
  });

  it('makes a change once more on the settings someone else saved first', async () => {
    server.use(
      signedIn,
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, () => HttpResponse.json(ready)),
    );
    const theirs = { ...DRAFT, name: 'Their spring' };
    const backend = contestSettings({ current: DRAFT, conflictWith: theirs });
    server.use(...backend.handlers);
    const user = userEvent.setup();
    renderApp(CONTEST);

    const card = await status();
    const open = await within(card).findByRole('button', { name: 'Open the contest' });
    await waitFor(() => expect(open).toBeEnabled());
    await user.click(open);
    const dialog = await screen.findByRole('dialog', { name: 'Open the contest?' });
    await user.click(within(dialog).getByRole('button', { name: 'Open the contest' }));

    await waitFor(() => expect(backend.sent).toHaveLength(2));
    expect(backend.sent[1]).toMatchObject({
      token: 'token-2',
      values: { ...theirs, state: 'published' },
    });
    expect(within(card).queryByRole('alert')).toBeNull();
  });

  it('offers a manager none of the buttons, which are an admin’s', async () => {
    server.use(
      ...signedInAs('manager'),
      ...repoFiles,
      http.get(`${CONTEST_API}/organise/tasks`, () => HttpResponse.json(ready)),
    );
    settingsAt(DRAFT);
    renderApp(CONTEST);

    const card = await status();
    expect(await within(card).findByText('Read only')).toBeVisible();
    expect(within(card).queryByRole('button', { name: 'Open the contest' })).toBeNull();
  });
});
