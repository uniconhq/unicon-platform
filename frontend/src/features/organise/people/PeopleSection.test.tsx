import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
import type { Holder } from '@/api/schema';
import { renderApp } from '@/test/render';
import { problem, server, signedIn, signedInAs, someone } from '@/test/server';
import { contestList, taskList } from '@/test/organiser';
import { ABILITIES } from '@/test/may';

const ORG_ROLES = '/api/v1/orgs/:org/roles';
const CONTEST_ROLES = '/api/v1/orgs/:org/contests/:contest/roles';

function holder(
  person: Partial<Holder['user']> = {},
  overrides: Partial<Omit<Holder, 'user'>> = {},
): Holder {
  return {
    user: { id: 21, username: 'dee', name: 'Dee Tan', avatar_url: null, ...person },
    role: 'manager',
    at_names: { org: 'acme', contest: null, task: null },
    may_change: true,
    ...overrides,
  };
}

const kennyAdmin = holder(
  { id: someone.user.id, username: someone.user.username, name: someone.user.name },
  { role: 'admin' },
);

/** An org whose holders change as the routes are called, and what was sent. */
function orgWith(start: Holder[]) {
  let holders = start;
  const sent: { method: string; body?: unknown; path: string }[] = [];
  server.use(
    signedIn,
    contestList,
    http.get(ORG_ROLES, () => HttpResponse.json(holders)),
    http.post(ORG_ROLES, async ({ request }) => {
      const body = (await request.json()) as { username: string; role: Holder['role'] };
      sent.push({ method: 'POST', body, path: new URL(request.url).pathname });
      const others = holders.filter((found) => found.user.username !== body.username);
      holders = [
        ...others,
        holder({ id: 30, username: body.username }, { role: body.role }),
      ];
      return new HttpResponse(null, { status: 204 });
    }),
    http.delete(`${ORG_ROLES}/:user_id`, ({ request, params }) => {
      sent.push({ method: 'DELETE', path: new URL(request.url).pathname });
      holders = holders.filter((found) => String(found.user.id) !== params.user_id);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return sent;
}

/** The row a person's username heads, with or without "(you)". */
function row(name: string): HTMLElement {
  const table = screen.getByRole('table', { name: / organisers$/ });
  const found = within(table)
    .getAllByRole('rowheader')
    .find((header) => {
      const first = header.querySelector('span')?.textContent;
      return first === name || first === `${name} (you)`;
    })
    ?.closest('tr');
  if (found === undefined || found === null) throw new Error(`${name} is not in a row`);
  return found;
}

describe('the organisers section', () => {
  it('lists who holds a role at the org, with the role and where it was given', async () => {
    orgWith([kennyAdmin, holder()]);
    renderApp('/orgs/acme/organisers');

    await screen.findByRole('table', { name: 'Org organisers' });
    expect(
      within(screen.getByRole('table', { name: 'Org organisers' }))
        .getAllByRole('columnheader')
        .map((header) => header.textContent),
    ).toEqual(['Person', 'Role', 'Given at', 'Actions']);
    expect(within(row('kenny')).getByText('kenny (you)')).toBeVisible();
    expect(within(row('kenny')).getByText('Admin')).toBeVisible();
    expect(within(row('dee')).getByText('Manager')).toBeVisible();
    expect(within(row('dee')).getByText('This org')).toBeVisible();
  });

  it('offers no way to add someone: a person joins only by accepting an invite', async () => {
    orgWith([kennyAdmin]);
    renderApp('/orgs/acme/organisers');

    await screen.findByRole('table', { name: 'Org organisers' });
    expect(screen.queryByRole('form', { name: 'Add someone' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add' })).not.toBeInTheDocument();
    expect(screen.getByRole('form', { name: 'Invite someone' })).toBeVisible();
    expect(
      screen.getByText('Someone becomes an organiser here by accepting an invite.'),
    ).toBeVisible();
  });

  it('moves someone to another role', async () => {
    const sent = orgWith([kennyAdmin, holder()]);
    const user = userEvent.setup();
    renderApp('/orgs/acme/organisers');

    await screen.findByRole('table', { name: / organisers$/ });
    await user.click(screen.getByRole('button', { name: 'Change role of dee' }));
    const form = screen.getByRole('form', { name: 'Change role of dee' });
    await user.click(within(form).getByRole('radio', { name: 'Observer' }));
    await user.click(within(form).getByRole('button', { name: 'Save' }));

    // The save replaces dee's row with a new one, so the row is found afresh each try.
    await waitFor(() => expect(within(row('dee')).getByText('Observer')).toBeVisible());
    expect(sent[0]).toEqual({
      method: 'POST',
      body: { username: 'dee', role: 'observer' },
      path: '/api/v1/orgs/acme/roles',
    });
  });

  it('removes a role after asking', async () => {
    const sent = orgWith([kennyAdmin, holder()]);
    const user = userEvent.setup();
    renderApp('/orgs/acme/organisers');

    await screen.findByRole('table', { name: / organisers$/ });
    await user.click(screen.getByRole('button', { name: 'Remove dee' }));
    const dialog = await screen.findByRole('dialog', { name: 'Remove dee’s role?' });
    await user.click(within(dialog).getByRole('button', { name: 'Remove' }));

    await screen.findByRole('table', { name: / organisers$/ });
    expect(
      within(screen.getByRole('table', { name: 'Org organisers' })).queryByText('dee'),
    ).not.toBeInTheDocument();
    expect(sent).toEqual([{ method: 'DELETE', path: '/api/v1/orgs/acme/roles/21' }]);
  });

  it('keeps the last admin and says why', async () => {
    orgWith([kennyAdmin]);
    server.use(
      http.delete(`${ORG_ROLES}/:user_id`, () =>
        problem(409, 'sole_admin', {
          detail: 'Someone else has to be an admin of acme first.',
          scopes: [{ kind: 'org', name: 'acme' }],
        }),
      ),
    );
    const user = userEvent.setup();
    renderApp('/orgs/acme/organisers');

    await screen.findByRole('table', { name: / organisers$/ });
    await user.click(screen.getByRole('button', { name: 'Remove kenny' }));
    const dialog = await screen.findByRole('dialog', {
      name: 'Give up your role at this org?',
    });
    await user.click(within(dialog).getByRole('button', { name: 'Remove' }));

    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent('Couldn’t change the role');
    expect(alert).toHaveTextContent('Someone else has to be an admin of acme first.');
  });

  it('keeps the last admin from stepping down to another role, and says why', async () => {
    orgWith([kennyAdmin, holder()]);
    server.use(
      http.post(ORG_ROLES, () =>
        problem(409, 'sole_admin', {
          detail: 'Someone else has to be an admin of acme first.',
          scopes: [{ kind: 'org', name: 'acme' }],
        }),
      ),
    );
    const user = userEvent.setup();
    renderApp('/orgs/acme/organisers');

    await screen.findByRole('table', { name: / organisers$/ });
    await user.click(screen.getByRole('button', { name: 'Change role of kenny' }));
    const form = screen.getByRole('form', { name: 'Change role of kenny' });
    await user.click(within(form).getByRole('radio', { name: 'Manager' }));
    await user.click(within(form).getByRole('button', { name: 'Save' }));

    const alert = await within(row('kenny')).findByRole('alert');
    expect(alert).toHaveTextContent('Couldn’t change the role');
    expect(alert).toHaveTextContent('Someone else has to be an admin of acme first.');
    expect(within(row('kenny')).getByRole('cell', { name: 'Admin' })).toBeVisible();
  });

  it('offers a manager only the roles a manager may give, as Invite does', async () => {
    server.use(
      ...signedInAs('manager'),
      taskList,
      http.get(CONTEST_ROLES, () =>
        HttpResponse.json([
          holder({ id: 40, username: 'lee' }, { role: 'admin', may_change: false }),
          holder(
            { id: someone.user.id, username: someone.user.username },
            {
              role: 'manager',
              at_names: { org: 'acme', contest: 'spring', task: null },
            },
          ),
        ]),
      ),
    );
    const user = userEvent.setup();
    renderApp('/orgs/acme/contests/spring/organisers');

    await screen.findByRole('table', { name: 'Contest organisers' });
    expect(within(row('lee')).getByText('The org')).toBeVisible();
    expect(
      within(row('lee')).getByRole('link', { name: 'Change it there' }),
    ).toHaveAttribute('href', '/orgs/acme/organisers');
    expect(within(row('lee')).queryByRole('button')).not.toBeInTheDocument();
    expect(within(row('kenny')).getByText('This contest')).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'Change role of kenny' }));
    const form = screen.getByRole('form', { name: 'Change role of kenny' });
    const roles = within(form).getByRole('radiogroup', { name: 'Role' });
    expect(
      within(roles)
        .getAllByRole('radio')
        .map((option) => option.getAttribute('value')),
    ).toEqual(['manager', 'observer']);
  });

  it('keeps a refusal about the role that was sent while another is picked', async () => {
    server.use(
      // An admin whose admin role was taken away since the page was read.
      ...signedInAs('admin'),
      taskList,
      http.get(CONTEST_ROLES, () =>
        HttpResponse.json([
          holder(
            { id: 41, username: 'kim' },
            {
              role: 'manager',
              at_names: { org: 'acme', contest: 'spring', task: null },
            },
          ),
        ]),
      ),
      http.post(CONTEST_ROLES, () =>
        problem(403, 'forbidden', {
          detail: 'Only an admin of acme/spring may grant admin there.',
        }),
      ),
    );
    const user = userEvent.setup();
    renderApp('/orgs/acme/contests/spring/organisers');

    await screen.findByRole('table', { name: / organisers$/ });
    await user.click(screen.getByRole('button', { name: 'Change role of kim' }));
    const form = screen.getByRole('form', { name: 'Change role of kim' });
    await user.click(within(form).getByRole('radio', { name: 'Admin' }));
    await user.click(within(form).getByRole('button', { name: 'Save' }));

    const alert = await within(row('kim')).findByRole('alert');
    expect(alert).toHaveTextContent('Couldn’t change the role');
    expect(alert).toHaveTextContent(
      'Only an admin of acme/spring may grant admin there.',
    );
    await user.click(within(form).getByRole('radio', { name: 'Observer' }));
    expect(within(row('kim')).getByRole('alert')).toHaveTextContent(
      'Only an admin of acme/spring may grant admin there.',
    );
  });

  it('does not promise contest contestant access to a task-only role', async () => {
    server.use(
      ...signedInAs('observer'),
      taskList,
      http.get('/api/v1/orgs/:org/contests/:contest/tasks/:task/roles', () =>
        HttpResponse.json([]),
      ),
    );
    renderApp('/orgs/acme/contests/spring/tasks/sum/organisers');
    const matrix = await screen.findByRole('group', { name: 'What each role can do' });
    expect(matrix).toHaveTextContent('Build, publish and rejudge the task.');
    expect(matrix).not.toHaveTextContent(/contestants/);
  });

  it('says what each role can do as the server says it', async () => {
    server.use(
      ...signedInAs('observer'),
      http.get(ORG_ROLES, () => HttpResponse.json([])),
      http.get('/api/v1/roles/abilities', () =>
        HttpResponse.json({
          ...ABILITIES,
          org: {
            ...ABILITIES.org,
            admin: { below: 'manager', adds: ['Rename the org.'] },
          },
        }),
      ),
    );
    renderApp('/orgs/acme/organisers');

    const admin = within(
      await screen.findByRole('group', { name: 'What each role can do' }),
    ).getByRole('region', { name: 'Admin' });
    expect(
      within(admin)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['Everything a manager can do, and:', 'Rename the org.']);
  });

  it('shows an observer the list and nothing to change', async () => {
    server.use(
      ...signedInAs('observer'),
      http.get(ORG_ROLES, () => HttpResponse.json([holder({}, { may_change: false })])),
    );
    renderApp('/orgs/acme/organisers');
    const matrix = await screen.findByRole('group', { name: 'What each role can do' });
    expect(
      within(matrix)
        .getAllByRole('heading')
        .map((heading) => heading.textContent),
    ).toEqual(['Admin', 'Manager', 'Observer']);
    expect(matrix).toHaveTextContent('Everything a manager can do, and:');
    expect(matrix).toHaveTextContent('Everything an observer can do, and:');
    expect(matrix).toHaveTextContent('Give or take the admin role.');
    expect(matrix).toHaveTextContent('See everything here, without changing anything.');

    await screen.findByRole('table', { name: / organisers$/ });
    expect(
      screen.queryByRole('button', { name: /Change role/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('form', { name: 'Invite someone' }),
    ).not.toBeInTheDocument();
  });

  it('is not shown to someone whose role is only at one of the tasks', async () => {
    server.use(
      // A manager of one of its tasks alone may do nothing at the contest.
      ...signedInAs(null),
    );
    renderApp('/orgs/acme/contests/spring/organisers');

    await screen.findByRole('heading', { name: 'Contest organisers', level: 1 });
    expect(
      await screen.findByText("Only the contest's own organisers see this list."),
    ).toBeVisible();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });
});
