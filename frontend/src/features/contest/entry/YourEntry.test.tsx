import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
import type { ContestHome, MyEntry } from '@/api/schema';
import { renderApp } from '@/test/render';
import { problem, server, signedIn } from '@/test/server';
import { CONTEST_API, contestant, entry, home } from '@/test/contestant';

const PAGE = '/contests/acme/spring';
const MINE = `${CONTEST_API}/contestants/mine`;

/** A contest entered in teams of two or three, fixed at its start. */
const teams = { most: 3, fewest: 2, locks: 'start' } satisfies Partial<MyEntry>;

/** What the server says of changing a team that is fixed now. */
const FIXED =
  "Who is in this team is fixed now. Only the contest's organisers can change it.";

/** kenny's team Red with carol in it, approved, until a test says otherwise. */
const red = contestant({
  name: 'Red',
  display_name: 'Red',
  status: 'approved',
  members: [
    ...contestant().members,
    {
      user_id: 20,
      user: { id: 20, username: 'carol', name: null, avatar_url: null },
      way_kind: 'signup',
      way_name: 'NUS students',
      joined_at: '2026-09-12T09:10:00Z',
    },
  ],
});

/** The home answering with the entry `entry` gives, read afresh each time. */
function homeWith(make: () => MyEntry, more: Partial<ContestHome> = {}) {
  return http.get(`${CONTEST_API}/home`, () =>
    HttpResponse.json(home({ registration: make(), ...more })),
  );
}

async function yourEntry(): Promise<HTMLElement> {
  return screen.findByRole('region', { name: 'Your entry' });
}

describe('your entry in a contest entered in teams', () => {
  it('registers a team by its name', async () => {
    let body: unknown = null;
    server.use(
      signedIn,
      homeWith(() => entry(teams)),
      http.post(`${CONTEST_API}/contestants`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(red, { status: 201 });
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const part = await yourEntry();
    expect(part).toHaveTextContent('A team has 2 to 3 people.');
    await user.type(within(part).getByRole('textbox', { name: /Team name/ }), ' Red ');
    await user.click(within(part).getByRole('button', { name: 'Register the team' }));

    await screen.findByRole('region', { name: 'Your entry' });
    expect(body).toEqual({ name: 'Red', code: null });
  });

  it('shows the team’s members, how each came in, and the rules plainly', async () => {
    server.use(
      signedIn,
      homeWith(() => entry({ ...teams, contestant: red })),
    );
    renderApp(PAGE);

    const part = await yourEntry();
    expect(
      within(part).getByRole('status', { name: 'Registration' }),
    ).toHaveTextContent('Your team is in');
    const members = within(part).getByRole('list', { name: 'Members' });
    const [kenny, carol] = within(members).getAllByRole('listitem');
    expect(kenny).toHaveTextContent('You · Signed up');
    expect(carol).toHaveTextContent('Signed up: NUS students');
    expect(part).toHaveTextContent(
      'Until the contest starts, any member may invite others, rename the team or leave it.',
    );
  });

  it('invites by username or email address, and withdraws an invite', async () => {
    const bodies: unknown[] = [];
    const withdrawn: string[] = [];
    const waiting = contestant({
      ...red,
      invites: [
        {
          invite: 'i-dee',
          username: 'dee',
          email: null,
          invited_by: 20,
          by_organiser: false,
          expires_at: '2026-09-20T09:00:00Z',
        },
      ],
    });
    server.use(
      signedIn,
      homeWith(() => entry({ ...teams, most: 4, contestant: waiting })),
      http.post(`${MINE}/invites`, async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({}, { status: 201 });
      }),
      http.delete(`${MINE}/invites/:invite`, ({ params }) => {
        withdrawn.push(String(params.invite));
        return HttpResponse.json({});
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const part = await yourEntry();
    const invited = within(part).getByRole('list', { name: 'Invited, not joined yet' });
    expect(invited).toHaveTextContent('Invited by carol');
    const field = within(part).getByRole('textbox', { name: /Username or email/ });
    await user.type(field, 'eve@example.org');
    await user.click(within(part).getByRole('button', { name: 'Invite' }));
    expect(
      await within(part).findByText(
        'Invited eve@example.org. They join once they accept.',
      ),
    ).toBeVisible();
    await user.click(
      within(part).getByRole('button', { name: 'Withdraw the invite for dee' }),
    );

    expect(bodies).toEqual([{ email: 'eve@example.org' }]);
    expect(withdrawn).toEqual(['i-dee']);
  });

  it('says the team is full, counting the invites waiting', async () => {
    const full = contestant({
      ...red,
      invites: [
        {
          invite: 'i-dee',
          username: 'dee',
          email: null,
          invited_by: 7,
          by_organiser: false,
          expires_at: '2026-09-20T09:00:00Z',
        },
      ],
    });
    server.use(
      signedIn,
      homeWith(() =>
        entry({
          ...teams,
          contestant: full,
          may: {
            rename: null,
            invite:
              'A team in this contest can have at most 3 people, counting the invites still waiting, and this one is full.',
            leave: null,
            move: null,
          },
        }),
      ),
    );
    renderApp(PAGE);

    const part = await yourEntry();
    const field = within(part).getByRole('textbox', { name: /Username or email/ });
    expect(field).toBeDisabled();
    expect(field).toHaveAccessibleDescription(
      'A team in this contest can have at most 3 people, counting the invites still waiting, and this one is full.',
    );
  });

  it('renames the team and leaves it, asked first', async () => {
    const sent: unknown[] = [];
    let left = false;
    server.use(
      signedIn,
      homeWith(() => entry({ ...teams, contestant: red })),
      http.put(`${MINE}/name`, async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json(red);
      }),
      http.post(`${MINE}/leave`, () => {
        left = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const part = await yourEntry();
    await user.click(
      within(part).getByRole('button', { name: 'Edit the team’s name' }),
    );
    const name = within(part).getByRole('textbox', { name: 'Team name' });
    await user.clear(name);
    await user.type(name, 'Crimson');
    await user.click(within(part).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(within(part).queryByRole('textbox', { name: 'Team name' })).toBeNull(),
    );
    await user.click(within(part).getByRole('button', { name: 'Leave the team' }));
    const dialog = await screen.findByRole('dialog', { name: 'Leave Red?' });
    expect(dialog).toHaveTextContent(
      'You lose access to the team’s submissions and questions.',
    );
    await user.click(within(dialog).getByRole('button', { name: 'Leave' }));

    await screen.findByRole('region', { name: 'Your entry' });
    expect(sent).toEqual([{ name: 'Crimson' }]);
    await expect.poll(() => left).toBe(true);
  });

  it('renames the team from Edit beside its name, Cancel and Escape sending nothing, and keeps Invite someone to the invite', async () => {
    const sent: unknown[] = [];
    server.use(
      signedIn,
      homeWith(() => entry({ ...teams, contestant: red })),
      http.put(`${MINE}/name`, async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json(red);
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const part = await yourEntry();
    // Under Invite someone, only the invite.
    expect(within(part).queryByRole('form', { name: 'Rename your team' })).toBeNull();
    expect(within(part).queryByRole('textbox', { name: 'Team name' })).toBeNull();
    const edit = within(part).getByRole('button', { name: 'Edit the team’s name' });
    expect(edit.closest('div')).toHaveTextContent('Red');

    await user.click(edit);
    const form = within(part).getByRole('form', { name: 'Rename your team' });
    const name = within(form).getByRole('textbox', { name: 'Team name' });
    expect(name).toHaveValue('Red');
    expect(name).toHaveFocus();
    await user.type(name, ' Two');
    await user.click(within(form).getByRole('button', { name: 'Cancel' }));
    expect(within(part).queryByRole('textbox', { name: 'Team name' })).toBeNull();
    await waitFor(() =>
      expect(
        within(part).getByRole('button', { name: 'Edit the team’s name' }),
      ).toHaveFocus(),
    );

    await user.click(
      within(part).getByRole('button', { name: 'Edit the team’s name' }),
    );
    const again = within(part).getByRole('textbox', { name: 'Team name' });
    expect(again).toHaveValue('Red');
    await user.type(again, ' Two{Escape}');
    expect(within(part).queryByRole('textbox', { name: 'Team name' })).toBeNull();

    await user.click(
      within(part).getByRole('button', { name: 'Edit the team’s name' }),
    );
    const last = within(part).getByRole('textbox', { name: 'Team name' });
    await user.clear(last);
    await user.type(last, 'Crimson{Enter}');
    await waitFor(() => expect(sent).toEqual([{ name: 'Crimson' }]));
  });

  it('greys Edit for a team the server will not rename, saying why', async () => {
    server.use(
      signedIn,
      homeWith(() =>
        entry({
          ...teams,
          contestant: { ...red, locked: true },
          may: { rename: FIXED, invite: FIXED, leave: FIXED, move: null },
        }),
      ),
    );
    renderApp(PAGE);

    const part = await yourEntry();
    expect(part).toHaveTextContent('Red');
    const edit = within(part).getByRole('button', { name: 'Edit the team’s name' });
    expect(edit).toHaveAttribute('aria-disabled', 'true');
    expect(edit).toHaveAccessibleDescription(FIXED);
    // Still reached by the keyboard, and a click does nothing.
    await userEvent.click(edit);
    expect(within(part).queryByRole('textbox', { name: 'Team name' })).toBeNull();
  });

  it('greys every change once the team is fixed, saying why', async () => {
    server.use(
      signedIn,
      homeWith(() =>
        entry({
          ...teams,
          contestant: { ...red, locked: true },
          may: { rename: FIXED, invite: FIXED, leave: FIXED, move: null },
        }),
      ),
    );
    renderApp(PAGE);

    const part = await yourEntry();
    expect(part).toHaveTextContent(
      'Your team is fixed now: only the organisers can change who is in it.',
    );
    const field = within(part).getByRole('textbox', { name: /Username or email/ });
    expect(field).toBeDisabled();
    expect(field).toHaveAccessibleDescription(FIXED);
    const leave = within(part).getByRole('button', { name: 'Leave the team' });
    expect(leave).toHaveAttribute('aria-disabled', 'true');
    expect(leave).toHaveAccessibleDescription(FIXED);
  });

  it('says leaving deletes a team nobody else is in', async () => {
    server.use(
      signedIn,
      homeWith(() =>
        entry({
          ...teams,
          contestant: contestant({ name: 'Red', display_name: 'Red' }),
          leaving_deletes: true,
        }),
      ),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const part = await yourEntry();
    await user.click(within(part).getByRole('button', { name: 'Leave the team' }));
    const dialog = await screen.findByRole('dialog', { name: 'Leave Red?' });
    expect(dialog).toHaveTextContent('Nobody is left in it, so the team is deleted.');
  });

  it('says a team short of people is not complete yet', async () => {
    server.use(
      signedIn,
      homeWith(() =>
        entry({ ...teams, contestant: contestant({ name: 'Red', complete: false }) }),
      ),
    );
    renderApp(PAGE);

    expect(
      within(await yourEntry()).getByRole('status', { name: 'Registration' }),
    ).toHaveTextContent(
      'Your team is not complete yetA team needs at least 2 people before it can be approved. Invite the others below.',
    );
  });

  it('sends a team short of people to the organisers once it is fixed', async () => {
    server.use(
      signedIn,
      homeWith(() =>
        entry({
          ...teams,
          contestant: contestant({ name: 'Red', complete: false, locked: true }),
        }),
      ),
    );
    renderApp(PAGE);

    expect(
      within(await yourEntry()).getByRole('status', { name: 'Registration' }),
    ).toHaveTextContent(
      'Your team is not complete yetA team needs at least 2 people before it can be approved. Your team is fixed now, so ask the organisers to add the others.',
    );
  });

  it('joins a team that invited the person, saying it moves them', async () => {
    const accepted: string[] = [];
    const own = contestant({ name: 'Solo', display_name: 'Solo' });
    server.use(
      signedIn,
      homeWith(() =>
        entry({
          ...teams,
          contestant: own,
          invitations: [
            {
              invite: 'i-blue',
              contestant: { id: 'e-blue', name: 'Blue' },
              by_organiser: false,
              expires_at: '2026-09-20T09:00:00Z',
            },
          ],
        }),
      ),
      http.post('/api/v1/me/invites/:invite/accept', ({ params }) => {
        accepted.push(String(params.invite));
        return HttpResponse.json({ invite: {}, entered: null });
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const part = await yourEntry();
    expect(part).toHaveTextContent(
      'Accepting one moves you out of Solo and into the team that invited you.',
    );
    await user.click(within(part).getByRole('button', { name: 'Join Blue' }));
    await expect.poll(() => accepted).toEqual(['i-blue']);
  });

  it('cannot join another team once its own has submitted', async () => {
    server.use(
      signedIn,
      homeWith(() =>
        entry({
          ...teams,
          contestant: { ...red, submitted: true },
          may: {
            rename: null,
            invite: null,
            leave: null,
            move: 'You are already in another team in this contest, and can no longer leave it.',
          },
          invitations: [
            {
              invite: 'i-blue',
              contestant: { id: 'e-blue', name: 'Blue' },
              by_organiser: true,
              expires_at: '2026-09-20T09:00:00Z',
            },
          ],
        }),
      ),
    );
    renderApp(PAGE);

    const part = await yourEntry();
    expect(part).toHaveTextContent(
      'You are already in another team in this contest, and can no longer leave it.',
    );
    const join = within(part).getByRole('button', { name: 'Join Blue' });
    expect(join).toHaveAttribute('aria-disabled', 'true');
    expect(join).toHaveAccessibleDescription(
      'You are already in another team in this contest, and can no longer leave it.',
    );
  });

  it('sends a team name as typed and says why the server refused it', async () => {
    let body: unknown = null;
    server.use(
      signedIn,
      homeWith(() => entry(teams)),
      http.post(`${CONTEST_API}/contestants`, async ({ request }) => {
        body = await request.json();
        return problem(422, 'invalid_contestant_name', {
          detail: 'A name is at most 60 characters.',
        });
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const part = await yourEntry();
    const name = within(part).getByRole('textbox', { name: /Team name/ });
    await user.click(name);
    await user.paste('r'.repeat(61));
    await user.click(within(part).getByRole('button', { name: 'Register the team' }));

    const alert = await within(part).findByRole('alert');
    expect(alert).toHaveTextContent('A name is at most 60 characters.');
    expect(body).toEqual({ name: 'r'.repeat(61), code: null });
  });

  it('says a refusal in words until it is dismissed', async () => {
    server.use(
      signedIn,
      homeWith(() => entry({ ...teams, contestant: red })),
      http.post(`${MINE}/invites`, () => problem(403, 'roster_locked')),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const part = await yourEntry();
    await user.type(
      within(part).getByRole('textbox', { name: /Username or email/ }),
      'dee',
    );
    await user.click(within(part).getByRole('button', { name: 'Invite' }));

    const alert = await within(part).findByRole('alert');
    expect(alert).toHaveTextContent('roster_locked detail');
    await user.click(within(alert).getByRole('button', { name: 'Dismiss' }));
    expect(within(part).queryByRole('alert')).toBeNull();
  });
});

describe('your entry in a contest everyone enters alone', () => {
  it('shows no team, and withdraws the registration, asked first', async () => {
    let left = false;
    server.use(
      signedIn,
      homeWith(() => entry({ contestant: contestant() })),
      http.post(`${MINE}/leave`, () => {
        left = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const part = await yourEntry();
    expect(within(part).queryByRole('list', { name: 'Members' })).toBeNull();
    await user.click(
      within(part).getByRole('button', { name: 'Withdraw my registration' }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'Withdraw your registration?',
    });
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw' }));
    await expect.poll(() => left).toBe(true);
  });

  it('says why the person cannot register, from the refusal', async () => {
    server.use(
      signedIn,
      homeWith(() =>
        entry({
          can_register: false,
          refused: {
            code: 'domain_not_allowed',
            detail: 'This contest takes only some email addresses, and not yours.',
          },
        }),
      ),
    );
    renderApp(PAGE);

    expect(
      within(await yourEntry()).getByRole('status', { name: 'Registration' }),
    ).toHaveTextContent('This contest takes only some email addresses, and not yours.');
    expect(screen.queryByRole('button', { name: 'Register' })).toBeNull();
  });

  it('says the addresses could not be checked, and offers to try again', async () => {
    let reads = 0;
    server.use(
      signedIn,
      homeWith(() => {
        reads += 1;
        return entry({
          can_register: false,
          refused: {
            code: 'forgejo_unavailable',
            detail: 'Your email addresses could not be checked just now.',
          },
        });
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    const status = within(await yourEntry()).getByRole('status', {
      name: 'Registration',
    });
    expect(status).toHaveTextContent(
      'Your email addresses could not be checked just now.',
    );
    const before = reads;
    await user.click(within(status).getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(reads).toBeGreaterThan(before));
  });

  it('says the extra time the organisers gave', async () => {
    server.use(
      signedIn,
      homeWith(() =>
        entry({ contestant: contestant({ status: 'approved', time_extension: 1800 }) }),
      ),
    );
    renderApp(PAGE);

    expect(await yourEntry()).toHaveTextContent(
      'The organisers gave you 30 more minutes on every task.',
    );
  });

  it('names the tasks with extra time by their titles, and none that is not on the page', async () => {
    let on = ['sum', 'secret'];
    server.use(
      signedIn,
      homeWith(() =>
        entry({
          contestant: contestant({
            status: 'approved',
            time_extension: 1800,
            extension_tasks: on,
          }),
        }),
      ),
    );
    const { unmount } = renderApp(PAGE);
    expect(await yourEntry()).toHaveTextContent(
      'The organisers gave you 30 more minutes on Sum of Two.',
    );
    unmount();

    on = ['secret'];
    renderApp(PAGE);
    const section = await yourEntry();
    expect(within(section).getByRole('button', { name: /Withdraw/ })).toBeVisible();
    expect(section).not.toHaveTextContent('more minutes');
  });
});
