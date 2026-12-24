import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { delay, http, HttpResponse } from 'msw';
import { expectNoWordsWhileSent } from '@/test/sending';
import type { OrganisedContestant } from '@/api/schema';
import { renderApp } from '@/test/render';
import { problem, server, signedIn, signedInAs } from '@/test/server';
import { CONTEST_API, organisedContestant } from '@/test/contestant';

const PAGE = '/orgs/acme/contests/spring/contestants';
const ROWS = `${CONTEST_API}/organise/contestants`;

const dee = {
  user_id: 21,
  user: {
    id: 21,
    username: 'dee',
    name: null,
    email: 'dee@u.nus.edu',
    avatar_url: null,
  },
  way_kind: 'signup' as const,
  way_name: 'NUS students',
  joined_at: '2026-09-12T09:10:00Z',
};

/** Red, carol and dee, approved, with 30 minutes on sum. */
const red = organisedContestant({
  id: 'e-red',
  name: 'Red',
  display_name: 'Red',
  status: 'approved',
  time_extension: 1800,
  extension_tasks: ['sum'],
  members: [...organisedContestant().members, dee],
});

/** Blue, eve alone so far, waiting and short of people. */
const blue = organisedContestant({
  id: 'e-blue',
  name: 'Blue',
  display_name: 'Blue',
  complete: false,
  members: [
    {
      ...dee,
      user_id: 22,
      user: { ...dee.user, id: 22, username: 'eve', email: null },
      way_kind: 'invite',
      way_name: null,
    },
  ],
});

function row(name: string): HTMLElement {
  const table = screen.getByRole('table', { name: 'Contestants' });
  const found = within(table)
    .getAllByRole('row')
    .find((each) => within(each).queryByText(name) !== null);
  if (found === undefined) throw new Error(`${name} is not in a row`);
  return found;
}

/** The list as the actions change it, answering each with the contestant as it now
 * stands. */
function contestantsWith(start: OrganisedContestant[]) {
  let rows = start;
  const sent: { path: string; body: unknown }[] = [];
  const answer = (id: string, change: Partial<OrganisedContestant>) => {
    rows = rows.map((found) => (found.id === id ? { ...found, ...change } : found));
    return HttpResponse.json(rows.find((found) => found.id === id));
  };
  const note = async (request: Request) => {
    const text = await request.text();
    sent.push({
      path: new URL(request.url).pathname,
      body: text === '' ? null : (JSON.parse(text) as unknown),
    });
  };
  server.use(
    http.get(ROWS, () => HttpResponse.json(rows)),
    http.post(`${ROWS}/:id/approve`, async ({ request, params }) => {
      await note(request);
      return answer(String(params.id), { status: 'approved' });
    }),
    http.post(`${ROWS}/:id/reject`, async ({ request, params }) => {
      await note(request);
      return answer(String(params.id), { status: 'rejected', reason: 'No.' });
    }),
    http.post(`${ROWS}/:id/remove`, async ({ request, params }) => {
      await note(request);
      return answer(String(params.id), { status: 'removed' });
    }),
    http.put(`${ROWS}/:id/extension`, async ({ request, params }) => {
      await note(request);
      return answer(String(params.id), { time_extension: 600, extension_tasks: null });
    }),
    http.post(`${ROWS}/:id/members/:user/move`, async ({ request, params }) => {
      await note(request);
      return answer(String(params.id), {});
    }),
  );
  return sent;
}

describe('the contestants page', () => {
  it('lists each contestant with its members, how each came in, its status and extra time', async () => {
    server.use(signedIn);
    contestantsWith([red, blue]);
    renderApp(PAGE);

    await screen.findByRole('table', { name: 'Contestants' });
    expect(screen.getByText('2 contestants, 1 waiting for approval.')).toBeVisible();
    expect(
      screen.getAllByRole('columnheader').map((header) => header.textContent),
    ).toEqual(['Contestant', 'Registration', 'Extra time', 'Actions']);
    expect(row('Red')).toHaveTextContent('carol');
    expect(row('Red')).toHaveTextContent('carol@example.org');
    expect(row('Red')).toHaveTextContent('Signed up: NUS students');
    expect(row('Red')).toHaveTextContent('Approved');
    expect(row('Red')).toHaveTextContent('30 min on sum');
    expect(row('Blue')).toHaveTextContent('Invited');
    expect(row('Blue')).toHaveTextContent('Waiting for approval');
    expect(row('Blue')).toHaveTextContent('Too few members to be approved yet.');
    expect(
      within(row('Blue')).getByRole('button', { name: 'Approve Blue' }),
    ).toBeDisabled();
  });

  it('says a manager added someone, as only managers can', async () => {
    server.use(signedIn);
    contestantsWith([
      { ...red, members: [{ ...dee, way_kind: 'organiser', way_name: null }] },
    ]);
    renderApp(PAGE);

    await screen.findByRole('table', { name: 'Contestants' });
    expect(row('Red')).toHaveTextContent('Added by a manager');
  });

  it('filters by status, kept in the address', async () => {
    server.use(signedIn);
    contestantsWith([red, blue]);
    const user = userEvent.setup();
    const { router } = renderApp(PAGE);

    await user.selectOptions(
      await screen.findByRole('combobox', { name: 'Show' }),
      'approved',
    );

    expect(router.state.location.search).toBe('?status=approved');
    const table = screen.getByRole('table', { name: 'Contestants' });
    expect(within(table).getAllByRole('row')).toHaveLength(2);
    expect(table).not.toHaveTextContent('Blue');
  });

  it('approves, rejects with a reason and removes, asked first', async () => {
    server.use(signedIn);
    const waiting = organisedContestant();
    const other = organisedContestant({
      id: 'e-dee',
      display_name: 'dee',
      members: [dee],
    });
    const sent = contestantsWith([
      waiting,
      other,
      {
        ...red,
        name: null,
        display_name: 'finn',
        members: [
          { ...dee, user_id: 23, user: { ...dee.user, id: 23, username: 'finn' } },
        ],
      },
    ]);
    const user = userEvent.setup();
    renderApp(PAGE);

    await user.click(await screen.findByRole('button', { name: 'Approve carol' }));
    await waitFor(() => expect(row('carol')).toHaveTextContent('Approved'));

    await user.click(screen.getByRole('button', { name: 'Reject dee' }));
    await user.type(screen.getByRole('textbox', { name: /Reason/ }), 'No.');
    await user.click(
      within(screen.getByRole('form', { name: 'Reject dee' })).getByRole('button', {
        name: 'Reject',
      }),
    );
    await waitFor(() => expect(row('dee')).toHaveTextContent('Rejected'));

    await user.click(screen.getByRole('button', { name: 'Remove finn' }));
    const dialog = await screen.findByRole('dialog', { name: 'Remove finn?' });
    await user.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(row('finn')).toHaveTextContent('Removed'));

    expect(sent).toEqual([
      {
        path: '/api/v1/orgs/acme/contests/spring/organise/contestants/0e000000-0000-4000-8000-000000000020/approve',
        body: null,
      },
      {
        path: '/api/v1/orgs/acme/contests/spring/organise/contestants/e-dee/reject',
        body: { reason: 'No.' },
      },
      {
        path: '/api/v1/orgs/acme/contests/spring/organise/contestants/e-red/remove',
        body: null,
      },
    ]);
  });

  it('takes no more words of a reason while a rejection is sent', async () => {
    server.use(signedIn);
    contestantsWith([
      organisedContestant({ id: 'e-dee', display_name: 'dee', members: [dee] }),
    ]);
    server.use(http.post(`${ROWS}/:id/reject`, () => delay('infinite')));
    renderApp(PAGE);
    await userEvent.click(await screen.findByRole('button', { name: 'Reject dee' }));
    const form = within(screen.getByRole('form', { name: 'Reject dee' }));
    const reason = form.getByRole('textbox', { name: /Reason/ });
    await userEvent.type(reason, 'No.');
    await expectNoWordsWhileSent(reason, form.getByRole('button', { name: 'Reject' }));
  });

  it('sends extra time over a year and shows the refusal in the server’s words', async () => {
    server.use(signedIn);
    contestantsWith([red, blue]);
    const sent: unknown[] = [];
    server.use(
      http.put(`${ROWS}/:id/extension`, async ({ request }) => {
        sent.push(await request.json());
        return problem(422, 'invalid_extension', {
          detail: 'Extra time can be at most a year.',
        });
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);
    await user.click(
      await screen.findByRole('button', {
        name: 'Change the name, members and extra time of Red',
      }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'Red: name, members and extra time',
    });
    const minutes = within(dialog).getByRole('textbox', { name: /Extra minutes/ });
    await user.clear(minutes);
    await user.type(minutes, '600000');
    await user.click(
      within(dialog).getByRole('button', { name: 'Save the extra time' }),
    );

    expect(
      await within(dialog).findByText('Extra time can be at most a year.'),
    ).toBeVisible();
    expect(sent).toMatchObject([{ seconds: 36_000_000 }]);
  });

  it('shows hiding lines and confirms the exact extension that was asked about', async () => {
    server.use(signedIn);
    contestantsWith([red, blue]);
    const sent: unknown[] = [];
    server.use(
      http.put(`${ROWS}/:id/extension`, async ({ request }) => {
        const body = (await request.json()) as { confirm: boolean };
        sent.push(body);
        return body.confirm
          ? HttpResponse.json({ ...red, time_extension: 600 })
          : problem(409, 'confirmation_required', {
              hiding: ['Results shown since noon may have been kept.'],
            });
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);
    await user.click(
      await screen.findByRole('button', {
        name: 'Change the name, members and extra time of Red',
      }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'Red: name, members and extra time',
    });
    const minutes = within(dialog).getByRole('textbox', { name: /Extra minutes/ });
    await user.clear(minutes);
    await user.type(minutes, '10');
    await user.click(
      within(dialog).getByRole('button', { name: 'Save the extra time' }),
    );
    expect(
      await within(dialog).findByRole('list', {
        name: 'Contestants have already seen this',
      }),
    ).toHaveTextContent('Results shown since noon');
    await user.clear(minutes);
    await user.type(minutes, '20');
    await user.click(within(dialog).getByRole('button', { name: 'Save the change' }));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).toEqual({ ...(sent[0] as object), confirm: true });
  });

  it('gives extra time and moves a member to another team from the row’s Name, members, extra time', async () => {
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/tasks`, () => HttpResponse.json([{ name: 'sum' }])),
    );
    const sent = contestantsWith([red, blue]);
    const user = userEvent.setup();
    renderApp(PAGE);

    await user.click(
      await screen.findByRole('button', {
        name: 'Change the name, members and extra time of Red',
      }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'Red: name, members and extra time',
    });
    const minutes = within(dialog).getByRole('textbox', { name: /Extra minutes/ });
    await user.clear(minutes);
    await user.type(minutes, '10');
    await user.click(within(dialog).getByRole('checkbox', { name: 'On every task' }));
    await user.click(
      within(dialog).getByRole('button', { name: 'Save the extra time' }),
    );
    expect(await within(dialog).findByText('The extra time is saved.')).toBeVisible();

    await user.click(within(dialog).getByRole('button', { name: 'Move dee' }));
    await user.selectOptions(
      within(dialog).getByRole('combobox', { name: 'Move dee to' }),
      'e-blue',
    );
    expect(dialog).toHaveTextContent('and gain access to those of Blue instead.');
    await user.click(within(dialog).getByRole('button', { name: 'Move' }));

    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[0]).toEqual({
      path: '/api/v1/orgs/acme/contests/spring/organise/contestants/e-red/extension',
      body: { seconds: 600, tasks: null, confirm: false },
    });
    expect(sent[1]).toEqual({
      path: '/api/v1/orgs/acme/contests/spring/organise/contestants/e-red/members/21/move',
      body: { to: 'e-blue' },
    });
  });

  it.each(['rejected' as const, 'removed' as const])(
    'offers no extra time for a contestant %s, and no move into it',
    async (status) => {
      server.use(signedIn);
      contestantsWith([{ ...red, status }, blue]);
      const user = userEvent.setup();
      renderApp(PAGE);

      await user.click(
        await screen.findByRole('button', {
          name: 'Change the name, members and extra time of Red',
        }),
      );
      const dialog = await screen.findByRole('dialog');
      expect(dialog).toHaveTextContent(
        `It is ${status}, so it cannot be given extra time.`,
      );
      expect(
        within(dialog).queryByRole('textbox', { name: /Extra minutes/ }),
      ).toBeNull();
      expect(within(dialog).getByRole('button', { name: 'Move dee' })).toBeEnabled();
      await user.click(within(dialog).getByRole('button', { name: 'Close' }));

      await user.click(
        screen.getByRole('button', {
          name: 'Change the name, members and extra time of Blue',
        }),
      );
      const blues = await screen.findByRole('dialog');
      expect(within(blues).queryByRole('button', { name: 'Move eve' })).toBeNull();
      expect(
        within(blues).getByRole('textbox', { name: /Extra minutes/ }),
      ).toBeVisible();
    },
  );

  it('invites someone straight into a team', async () => {
    let body: unknown = null;
    server.use(
      signedIn,
      http.post(`${CONTEST_API}/invites`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({}, { status: 201 });
      }),
    );
    contestantsWith([red, blue]);
    const user = userEvent.setup();
    renderApp(PAGE);

    await user.click(
      await screen.findByRole('button', {
        name: 'Change the name, members and extra time of Blue',
      }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'Blue: name, members and extra time',
    });
    await user.type(
      within(dialog).getByRole('textbox', { name: /Invite someone into it/ }),
      'finn',
    );
    await user.click(within(dialog).getByRole('button', { name: 'Invite' }));

    expect(
      await within(dialog).findByText('Invited finn. They join Blue once they accept.'),
    ).toBeVisible();
    expect(body).toEqual({
      grants: 'contestant',
      username: 'finn',
      contestant: 'e-blue',
    });
  });

  it('keeps a team that has submitted from being deleted, saying why', async () => {
    server.use(signedIn);
    contestantsWith([{ ...red, submitted: true }]);
    const user = userEvent.setup();
    renderApp(PAGE);

    await user.click(
      await screen.findByRole('button', {
        name: 'Change the name, members and extra time of Red',
      }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'Red: name, members and extra time',
    });
    expect(
      within(dialog).queryByRole('button', { name: 'Delete this contestant' }),
    ).toBeNull();
    expect(dialog).toHaveTextContent('It has submitted, so it stays with its results.');
  });

  it('asks before approving a contestant whose extra time outlasts results shown, and approves once confirmed', async () => {
    server.use(signedIn);
    const sent = contestantsWith([organisedContestant()]);
    server.use(
      http.post(`${ROWS}/:id/approve`, async ({ request }) => {
        const text = await request.text();
        const body = text === '' ? null : (JSON.parse(text) as { confirm: boolean });
        sent.push({ path: 'approve', body });
        return body?.confirm === true
          ? HttpResponse.json(organisedContestant({ status: 'approved' }))
          : problem(409, 'confirmation_required', {
              hiding: ['Hidden results of sum were shown from 13:00.'],
            });
      }),
    );
    const user = userEvent.setup();
    renderApp(PAGE);

    await user.click(await screen.findByRole('button', { name: 'Approve carol' }));
    expect(
      await screen.findByRole('list', { name: 'Contestants have already seen this' }),
    ).toHaveTextContent('Hidden results of sum were shown from 13:00.');
    expect(row('carol')).not.toHaveTextContent('Approved');

    await user.click(screen.getByRole('button', { name: 'Approve all the same' }));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent.map((each) => each.body)).toEqual([null, { confirm: true }]);
    expect(
      screen.queryByRole('list', { name: 'Contestants have already seen this' }),
    ).toBeNull();
  });

  it('says a refusal where the action was taken', async () => {
    server.use(
      signedIn,
      http.post(`${ROWS}/:id/approve`, () =>
        problem(409, 'contestant_incomplete', { fewest: 2 }),
      ),
    );
    server.use(http.get(ROWS, () => HttpResponse.json([organisedContestant()])));
    const user = userEvent.setup();
    renderApp(PAGE);

    await user.click(await screen.findByRole('button', { name: 'Approve carol' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'contestant_incomplete detail',
    );
  });

  it('shows an observer the list without actions', async () => {
    server.use(...signedInAs('observer'));
    contestantsWith([red]);
    renderApp(PAGE);

    await screen.findByRole('table', { name: 'Contestants' });
    expect(screen.queryByRole('columnheader', { name: 'Actions' })).toBeNull();
    expect(
      screen.queryByRole('button', {
        name: 'Change the name, members and extra time of Red',
      }),
    ).toBeNull();
  });

  it('says when nobody has registered', async () => {
    server.use(signedIn);
    renderApp(PAGE);

    expect(await screen.findByText('Nobody has registered yet.')).toBeVisible();
  });
});
