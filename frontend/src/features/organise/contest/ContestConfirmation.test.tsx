import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import type { WriteFile, WriteSettings } from '@/api/schema';
import { renderApp } from '@/test/render';
import { problem, server, signedIn } from '@/test/server';
import {
  CONTEST_API,
  files,
  repoFiles,
  settingsOf,
  standingList,
} from '@/test/organiser';
import userEvent from '@/test/user-event';
import { specCatalogue } from '@/test/catalogue';

const CONTEST = '/orgs/acme/contests/spring';

type Sent = WriteFile | WriteSettings;

/**
 * The exact request is held until the question is answered, whether the
 * settings are saved as values or as the file's text.
 */
function asks() {
  const sent: Sent[] = [];
  const answer = async ({ request }: { request: Request }) => {
    const body = (await request.json()) as Sent;
    sent.push(body);
    return body.confirm
      ? HttpResponse.json({ version: 'v2', notes: [] })
      : problem(409, 'confirmation_required', {
          detail: 'The contest is running. Save it?',
          changes: ["The Standings leaderboard's columns change."],
          hiding: ['Contestants may have kept results shown since noon.'],
          asked: 'contest-v1',
        });
  };
  server.use(
    signedIn,
    standingList,
    ...repoFiles,
    http.get('/api/v1/blocks', () => HttpResponse.json(specCatalogue())),
    http.put(`${CONTEST_API}/files/:path`, answer),
    http.put(`${CONTEST_API}/settings`, answer),
  );
  return sent;
}

/** `by` is how the save sends the settings: as values or as the file's text. */
async function confirm(sent: Sent[], by: 'values' | 'content' = 'values') {
  const save = await screen.findByRole('button', { name: 'Save the change' });
  expect(screen.queryByRole('button', { name: 'Keep as draft' })).toBeNull();
  expect(
    screen.getByRole('list', { name: 'Contestants have already seen this' }),
  ).toHaveTextContent('results shown since noon');
  expect(sent).toHaveLength(1);
  expect(sent[0]).toHaveProperty(by);
  await userEvent.click(save);
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[1]).toEqual({ ...sent[0], confirm: true, asked: 'contest-v1' });
}

describe('contest writers answer the save question', () => {
  it('confirms the settings form', async () => {
    const sent = asks();
    renderApp(`${CONTEST}/settings`);
    const form = await screen.findByRole('form', { name: 'Contest settings' });
    await userEvent.type(
      within(form).getByRole('textbox', { name: 'Description' }),
      'Ours',
    );
    await userEvent.click(within(form).getByRole('button', { name: 'Save settings' }));
    await confirm(sent);
    expect(await screen.findByText('Saved.')).toBeVisible();
  });

  it('holds the settings as they were asked about, and gives the keyboard its place back on Cancel', async () => {
    asks();
    renderApp(`${CONTEST}/settings`);
    const form = await screen.findByRole('form', { name: 'Contest settings' });
    const name = within(form).getByRole('textbox', { name: 'Name' });
    await userEvent.type(name, ' again{Enter}');
    const cancel = await screen.findByRole('button', { name: 'Cancel' });
    expect(name).toBeDisabled();

    await userEvent.click(cancel);
    expect(name).toBeEnabled();
    expect(name).toHaveFocus();
  });

  it('confirms the entry form', async () => {
    const sent = asks();
    renderApp(`${CONTEST}/entry`);
    await userEvent.click(await screen.findByRole('button', { name: 'Email domain' }));
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Email domains' }),
      'u.nus.edu',
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Save how people enter' }),
    );
    await confirm(sent);
  });

  it('confirms the task timeline form', async () => {
    const sent = asks();
    renderApp(CONTEST);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Change A · sort in this contest' }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'A · sort in this contest',
    });
    const due = await within(dialog).findByRole('radiogroup', { name: 'Due' });
    await userEvent.click(within(due).getByRole('radio', { name: 'At a time' }));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await screen.findByRole('button', { name: 'Save the change' });
    expect(within(due).getByRole('radio', { name: 'At a time' })).toBeDisabled();
    await confirm(sent);
  });

  it('confirms the leaderboard form', async () => {
    const sent = asks();
    renderApp(`${CONTEST}/leaderboards`);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await confirm(sent);
  });

  it('confirms a task order change', async () => {
    const sent = asks();
    renderApp(CONTEST);
    const row = await screen.findByRole('listitem', { name: 'A · sort' });
    await userEvent.click(
      within(row).getByRole('button', { name: 'Move A · sort down' }),
    );
    await confirm(sent);
  });

  it('confirms a change of who sees it', async () => {
    const sent = asks();
    renderApp(`${CONTEST}/settings`);
    await userEvent.click(
      await screen.findByRole('radio', { name: 'Anyone, signed in or not' }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save settings' }));
    await confirm(sent);
  });

  it('confirms the stored contest settings without offering a draft', async () => {
    const sent = asks();
    server.use(
      http.get(`${CONTEST_API}/files/:path`, () =>
        HttpResponse.json({
          ...files['contest.yaml'],
          content: 'name: Spring\nstart: [\n',
        }),
      ),
      http.get(`${CONTEST_API}/settings`, () => HttpResponse.json(settingsOf(null))),
    );
    renderApp(`${CONTEST}/settings`);
    const text = await screen.findByRole('textbox', { name: 'contest.yaml' });
    await userEvent.type(text, 'x');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await confirm(sent, 'content');
  });
});
