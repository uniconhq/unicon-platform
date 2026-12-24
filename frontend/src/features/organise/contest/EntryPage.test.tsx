import { describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
import type { WriteSettings } from '@/api/schema';
import { expectAskedToLeave, expectLeavesAtOnce } from '@/test/leave';
import { renderApp } from '@/test/render';
import { problem, server, signedIn, signedInAs } from '@/test/server';
import { invite } from '@/test/invites';
import { CONTEST_API, contestSettings, repoFiles, taskList } from '@/test/organiser';
import { isoOf, localOf } from '../shared/times';

const PAGE = '/orgs/acme/contests/spring/entry';
const SETTINGS = `${CONTEST_API}/settings`;

const BASE = {
  name: 'Spring',
  start: '2026-06-01T09:00:00Z',
  end: '2026-06-01T14:00:00Z',
  state: 'draft',
  visibility: 'signed-in',
};

/** The contest's settings holding `current`, each save taken; the values each sent. */
function settings(current: Record<string, unknown>) {
  const backend = contestSettings({ current });
  server.use(taskList, ...backend.handlers, ...repoFiles);
  return backend.sent;
}

function registrationOf(sent: WriteSettings | undefined) {
  return sent?.values['registration'] as Record<string, unknown> | undefined;
}

async function openForm(): Promise<HTMLElement> {
  renderApp(PAGE);
  return screen.findByRole('group', { name: 'How people enter' });
}

function way(form: HTMLElement, name: string | RegExp) {
  return within(within(form).getByRole('group', { name }));
}

describe('how people enter', { timeout: 20_000 }, () => {
  it('starts a contest with no ways from a choice, and saves the way it makes', async () => {
    server.use(signedIn);
    const sent = settings(BASE);
    const user = userEvent.setup();
    const form = await openForm();

    await user.click(within(form).getByRole('button', { name: 'Email domain' }));
    fireEvent.change(way(form, 'Sign-up').getByLabelText('Email domains'), {
      target: { value: 'u.nus.edu' },
    });
    await user.click(
      within(form).getByRole('button', { name: 'Save how people enter' }),
    );

    expect(await screen.findByText('Saved.')).toBeVisible();
    expect(registrationOf(sent[0])).toEqual({
      ways: [{ signup: { domains: ['u.nus.edu'] } }],
    });
  });

  it('shows each way as a card, invites made right in the invite card', async () => {
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/invites`, () =>
        HttpResponse.json([
          invite({
            id: 'a',
            username: 'cal',
            grants: 'contestant',
            where: { org: 'acme', contest: 'spring', task: null },
          }),
        ]),
      ),
    );
    settings({
      ...BASE,
      registration: {
        capacity: 200,
        ways: [{ invite: {} }, { signup: { name: 'Visitors', code: 'visitors-2026' } }],
      },
    });
    const form = await openForm();

    const invited = way(form, 'People you invite');
    expect(await invited.findByRole('table', { name: 'Invites' })).toHaveTextContent(
      'cal',
    );
    expect(invited.getByRole('form', { name: 'Invite someone' })).toBeVisible();
    const visitors = way(form, 'Sign-up: Visitors');
    // What the name names, and everyone who reads it.
    const name = visitors.getByRole('textbox', { name: 'Name of this sign-up' });
    expect(name).toHaveValue('Visitors');
    expect(name).toHaveAttribute('placeholder', 'Such as NUS students');
    expect(name).toHaveAccessibleDescription(
      'Optional. Shown beside each person who came in this way: to you on the Contestants page, and to their teammates.',
    );
    expect(visitors.getByRole('checkbox', { name: 'Needs a code' })).toBeChecked();
    expect(visitors.getByLabelText('Code')).toHaveValue('visitors-2026');
    expect(
      visitors.getByRole('radio', { name: 'A manager approves each one' }),
    ).toBeChecked();
  });

  it('asks for a ticked condition to be filled in before saving', async () => {
    server.use(signedIn);
    settings({ ...BASE, registration: { ways: [{ signup: {} }] } });
    const user = userEvent.setup();
    const form = await openForm();

    await user.click(
      way(form, 'Sign-up').getByRole('checkbox', { name: 'Needs a code' }),
    );

    expect(
      within(form).getByRole('list', { name: 'To fix before saving' }),
    ).toHaveTextContent('Way in 1: enter its code, or untick “Needs a code”.');
    expect(
      within(form).getByRole('button', { name: 'Save how people enter' }),
    ).toBeDisabled();
  });

  it('sends a domain as typed and opens the one the save refused, focused', async () => {
    server.use(signedIn);
    const sent = settings({
      ...BASE,
      registration: { ways: [{ signup: { domains: ['u.nus.edu'] } }] },
    });
    const message =
      'Give a domain such as u.nus.edu, or *.nus.edu.sg to take nus.edu.sg and every domain under it.';
    server.use(
      http.put(SETTINGS, async ({ request }) => {
        sent.push((await request.json()) as WriteSettings);
        return problem(422, 'invalid_definition', {
          errors: [
            { path: ['registration', 'ways', 0, 'signup', 'domains', 0], message },
          ],
        });
      }),
    );
    const user = userEvent.setup();
    const form = await openForm();

    const domains = way(form, 'Sign-up').getByLabelText('Email domains');
    fireEvent.change(domains, { target: { value: '@U.nus.edu' } });
    await user.click(
      within(form).getByRole('button', { name: 'Save how people enter' }),
    );

    const alert = await screen.findByRole('alert');
    expect(registrationOf(sent[0])).toEqual({
      ways: [{ signup: { domains: ['@U.nus.edu'] } }],
    });
    const link = within(alert).getByRole('link', {
      name: 'How people enter, way 1: Email domains',
    });
    expect(alert).toHaveTextContent(message);
    await user.click(link);
    // The field's box opens at its first control, the tick above the domains.
    await waitFor(() =>
      expect(
        screen.getByRole('checkbox', { name: 'Only email addresses at these domains' }),
      ).toHaveFocus(),
    );
  });

  it('says at a code’s name what the server refuses it for, and opens it', async () => {
    server.use(signedIn);
    const sent = settings({
      ...BASE,
      registration: { ways: [{ signup: { code: 'visitors-2026' } }] },
    });
    const message =
      'A code needs at least 8 characters, so nobody can guess it. Make it longer.';
    server.use(
      http.put(SETTINGS, async ({ request }) => {
        sent.push((await request.json()) as WriteSettings);
        return problem(422, 'invalid_definition', {
          errors: [{ path: ['registration', 'ways', 0, 'signup', 'code'], message }],
        });
      }),
    );
    const user = userEvent.setup();
    const form = await openForm();

    fireEvent.change(way(form, 'Sign-up').getByLabelText('Code'), {
      target: { value: 'nus' },
    });
    await user.click(
      within(form).getByRole('button', { name: 'Save how people enter' }),
    );

    const alert = await screen.findByRole('alert');
    expect(sent).toHaveLength(1);
    expect(alert).toHaveTextContent(message);
    await user.click(
      within(alert).getByRole('link', { name: 'How people enter, way 1: Code' }),
    );
    await waitFor(() =>
      expect(screen.getByRole('checkbox', { name: 'Needs a code' })).toHaveFocus(),
    );
  });

  it('removes a way once asked, adds invites, and says when nobody can register', async () => {
    server.use(signedIn);
    const sent = settings({ ...BASE, registration: { ways: [{ signup: {} }] } });
    const user = userEvent.setup();
    const form = await openForm();

    await user.click(within(form).getByRole('button', { name: 'Remove Sign-up' }));
    const dialog = await screen.findByRole('dialog', { name: 'Remove Sign-up?' });
    await user.click(within(dialog).getByRole('button', { name: 'Remove' }));
    expect(within(form).getByRole('alert')).toHaveTextContent(
      'Nobody can register: the contest has no way in. Add one.',
    );
    await user.click(within(form).getByRole('button', { name: 'Add invites' }));
    expect(
      way(form, 'People you invite').getByText(
        'Save first, then invite people by username or email address here.',
      ),
    ).toBeVisible();
    await user.click(
      within(form).getByRole('button', { name: 'Save how people enter' }),
    );

    await screen.findByText('Saved.');
    expect(registrationOf(sent[0])).toEqual({ ways: [{ invite: {} }] });
  });

  it('sets when registration opens and closes, and how many may register', async () => {
    server.use(signedIn);
    const sent = settings(BASE);
    const user = userEvent.setup();
    const form = await openForm();

    const closes = within(form).getByRole('radiogroup', {
      name: 'Registration closes',
    });
    await user.click(within(closes).getByRole('radio', { name: 'At a time' }));
    // It starts at the contest's start, in the organiser's own time.
    expect(within(form).getByLabelText(/^Closes at/)).toHaveValue(
      localOf('2026-06-01T09:00:00Z'),
    );
    fireEvent.change(within(form).getByLabelText('Max number of contestants'), {
      target: { value: '300' },
    });
    await user.click(
      within(form).getByRole('button', { name: 'Save how people enter' }),
    );

    await screen.findByText('Saved.');
    const registration = registrationOf(sent[0]);
    expect(registration?.['capacity']).toBe(300);
    expect(Date.parse(String(registration?.['closes']))).toBe(
      Date.parse('2026-06-01T09:00:00Z'),
    );
  });

  it('says at its box that a limit is no whole number, and saves none meanwhile', async () => {
    server.use(signedIn);
    const sent = settings(BASE);
    const user = userEvent.setup();
    const form = await openForm();
    const limit = within(form).getByLabelText('Max number of contestants');
    const save = within(form).getByRole('button', { name: 'Save how people enter' });

    for (const typed of ['1,000', '100 teams', '2.5']) {
      fireEvent.change(limit, { target: { value: typed } });
      expect(limit).toHaveAccessibleDescription('Enter a whole number, such as 1000.');
      expect(save).toBeDisabled();
    }

    fireEvent.change(limit, { target: { value: '1000' } });
    expect(limit).not.toBeInvalid();
    await user.click(save);
    await screen.findByText('Saved.');
    expect(registrationOf(sent[0])).toEqual({ capacity: 1000 });
  });

  it.each([
    ['Registration opens', /^Opens at/, 'opens'],
    ['Registration closes', /^Closes at/, 'closes'],
  ])('%s at a time only once the time is chosen', async (choice, field, key) => {
    server.use(signedIn);
    const sent = settings({ ...BASE, registration: { capacity: 5 } });
    const user = userEvent.setup();
    const form = await openForm();
    const save = within(form).getByRole('button', { name: 'Save how people enter' });

    fireEvent.change(within(form).getByLabelText('Max number of contestants'), {
      target: { value: '6' },
    });
    const radios = within(within(form).getByRole('radiogroup', { name: choice }));
    await user.click(radios.getByRole('radio', { name: 'At a time' }));
    const time = within(form).getByLabelText(field);
    fireEvent.change(time, { target: { value: '' } });

    expect(time).toBeInvalid();
    expect(
      within(form).getByText('Choose a time, or pick another option.'),
    ).toBeVisible();
    expect(save).toBeDisabled();

    fireEvent.change(time, { target: { value: '2026-05-20T09:00' } });
    await user.click(save);
    await screen.findByText('Saved.');
    expect(registrationOf(sent[0])).toEqual({
      capacity: 6,
      [key]: isoOf('2026-05-20T09:00'),
    });
  });

  it('asks before leaving with changes not saved, and leaves at once after the save', async () => {
    server.use(signedIn);
    settings({ ...BASE, registration: { ways: [{ signup: {} }] } });
    const { router } = renderApp(PAGE);
    const add = await screen.findByRole('button', { name: 'Add invites' });
    await userEvent.click(add);

    await expectAskedToLeave(router, 'Your changes to how people enter');
    expect(screen.getByRole('group', { name: 'People you invite' })).toBeVisible();

    await userEvent.click(
      screen.getByRole('button', { name: 'Save how people enter' }),
    );
    await screen.findByText('Saved.');
    await expectLeavesAtOnce(router);
  });

  it('warns that nobody finds a contest only its contestants see to sign up', async () => {
    server.use(signedIn);
    settings({ ...BASE, visibility: 'hidden' });
    const form = await openForm();

    expect(within(form).getByRole('note')).toHaveTextContent(
      'Only contestants and organisers can see this contest, so nobody can find it to sign up.',
    );
  });

  it('opens a way’s approval from a link that names it', async () => {
    server.use(signedIn);
    settings({
      ...BASE,
      registration: {
        ways: [{ invite: {} }, { signup: { name: 'Students', approval: 'manual' } }],
      },
    });
    renderApp(`${PAGE}?field=approval&item=1`);

    const form = await screen.findByRole('group', { name: 'How people enter' });
    await waitFor(() =>
      expect(
        way(form, 'Sign-up: Students').getByRole('radio', {
          name: 'A manager approves each one',
        }),
      ).toHaveFocus(),
    );
  });

  it('keeps the page up for a link whose item or field is no name at all', async () => {
    server.use(signedIn);
    settings({ ...BASE, registration: { ways: [{ invite: {} }] } });
    renderApp(`${PAGE}?field=a"]&item="`);

    const form = await screen.findByRole('group', { name: 'How people enter' });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(
      within(form).getByRole('radio', { name: 'Approved straight away' }),
    ).toBeVisible();
  });

  it('opens the advanced part to focus an email pattern a link names', async () => {
    server.use(signedIn);
    settings({
      ...BASE,
      registration: {
        ways: [{ signup: { domains: ['u.nus.edu'], email_pattern: '^e' } }],
      },
    });
    renderApp(`${PAGE}?field=email_pattern&item=0`);

    const pattern = await screen.findByLabelText('Email pattern');
    await waitFor(() => expect(pattern).toHaveFocus());
    expect(pattern.closest('details')).toHaveAttribute('open');
  });

  it('shows a manager how people enter, to read', async () => {
    server.use(...signedInAs('manager'));
    settings({ ...BASE, registration: { ways: [{ signup: { code: 'x' } }] } });
    const form = await openForm();

    expect(screen.getByText('Read only')).toBeVisible();
    expect(way(form, 'Sign-up').getByLabelText('Code')).toBeDisabled();
    expect(within(form).queryByRole('button', { name: 'Remove Sign-up' })).toBeNull();
    expect(
      within(form).queryByRole('button', { name: 'Save how people enter' }),
    ).toBeNull();
  });
});
