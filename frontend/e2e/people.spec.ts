import { expect, test, type Page } from '@playwright/test';
import type { components } from '../src/api/schema';
import { invite as inviteOf } from '../src/test/invites';
import { json, refuse } from './answers';
import { stubContestantApi } from './contestant-api';
import { organiserState, stubOrganiserApi } from './organiser-api';

type Schemas = components['schemas'];

/**
 * Who is in a team, who organises, whose machines grade, and one's own
 * account, each changed by real clicks. The API is stubbed.
 */
const SPRING = '/api/v1/orgs/acme/contests/spring';
const RED = '0e000000-0000-4000-8000-000000000030';

const CAROL: Schemas['Person'] = {
  id: 20,
  username: 'carol',
  name: 'Carol',
  avatar_url: null,
};
const DAVE: Schemas['Person'] = {
  id: 21,
  username: 'dave',
  name: 'Dave',
  avatar_url: null,
};

/** Signs `person` in, with a role at the org when `role` is one. */
async function signedInAs(page: Page, person: Schemas['Person']) {
  await page.route('**/api/v1/me', (route) =>
    json(route, {
      user: { ...person, email: `${person.username}@example.org` },
      roles: [],
      orgs: [],
      contests: [],
      tasks: [],
      workflow_owners: [person.username],
      degraded: false,
    } satisfies Schemas['Me']),
  );
}

/** The one team of spring, which starts tomorrow, and the invites into it. */
function redTeam() {
  return {
    name: null as string | null,
    members: [] as Schemas['Person'][],
    invited: [] as string[],
    made: 0,
  };
}

/** Spring as `person` reads it: entered in teams of up to three. */
async function stubTeams(
  page: Page,
  person: Schemas['Person'],
  team: ReturnType<typeof redTeam>,
) {
  await stubContestantApi(page, true);
  await signedInAs(page, person);
  const inviteId = () => `0b6c3c1e-1d2f-4a5b-8c9d-0000000000${String(10 + team.made)}`;
  const contestant = (): Schemas['Contestant'] => ({
    id: RED,
    name: team.name,
    display_name: team.name ?? '',
    status: 'pending',
    registered_at: '2026-09-29T10:00:00Z',
    decided_at: null,
    reason: null,
    invites: team.invited.map((username) => ({
      invite: inviteId(),
      username,
      email: null,
      by_organiser: false,
      invited_by: CAROL.id,
      expires_at: '2026-10-13T10:00:00Z',
    })),
    time_extension: 0,
    extension_tasks: null,
    submitted: false,
    complete: team.members.length > 1,
    locked: false,
    members: team.members.map((member) => ({
      user_id: member.id,
      user: member,
      way_kind: member === CAROL ? 'signup' : 'invite',
      way_name: null,
      joined_at: '2026-09-29T10:00:00Z',
    })),
  });
  const invitation = (status: Schemas['Invite']['status']): Schemas['Invite'] =>
    inviteOf({
      id: inviteId(),
      where: { org: 'acme', contest: 'spring', task: null },
      grants: 'member',
      username: DAVE.username,
      contestant: { id: RED, name: team.name ?? '' },
      status,
    });
  const mine = () => team.members.includes(person);
  const asked = () => team.invited.includes(person.username);

  await page.route(`**${SPRING}/home`, (route) =>
    json(route, {
      where: { org: 'acme', contest: 'spring' },
      name: 'Spring 2026',
      description: '',
      start: '2026-09-30T09:00:00Z',
      end: '2026-09-30T12:00:00Z',
      state: 'published',
      organises: false,
      now: '2026-09-29T10:00:00Z',
      standing: [],
      tasks: [],
      registration: {
        contestant: mine() ? contestant() : null,
        invitations: asked()
          ? [
              {
                invite: inviteId(),
                contestant: { id: RED, name: team.name ?? '' },
                by_organiser: false,
                expires_at: '2026-10-13T10:00:00Z',
              },
            ]
          : [],
        registration_open: true,
        can_register: !mine(),
        asks_code: false,
        refused: null,
        most: 3,
        fewest: 2,
        locks: 'start',
        may: { rename: null, invite: null, leave: null, move: null },
        leaving_deletes: team.members.length === 1,
      },
    } satisfies Schemas['ContestHome']),
  );
  await page.route(`**${SPRING}/contestants`, (route) => {
    const body = route.request().postDataJSON() as Schemas['RegisterRequest'];
    team.name = body.name ?? null;
    team.members = [person];
    return json(route, contestant(), 201);
  });
  await page.route(`**${SPRING}/contestants/mine/name`, (route) => {
    team.name = (route.request().postDataJSON() as Schemas['NameRequest']).name;
    return json(route, contestant());
  });
  await page.route(`**${SPRING}/contestants/mine/leave`, (route) => {
    team.members = team.members.filter((member) => member !== person);
    return route.fulfill({ status: 204 });
  });
  await page.route(`**${SPRING}/contestants/mine/invites`, (route) => {
    const { username } = route
      .request()
      .postDataJSON() as Schemas['MemberInviteRequest'];
    team.made += 1;
    team.invited = [username ?? ''];
    return json(route, invitation('pending'), 201);
  });
  await page.route(`**${SPRING}/contestants/mine/invites/*`, (route) => {
    team.invited = [];
    return json(route, invitation('withdrawn'));
  });
  await page.route('**/api/v1/me/invites/*/accept', (route) => {
    team.members = [...team.members, person];
    team.invited = [];
    return json(route, {
      invite: invitation('accepted'),
      entered: {
        contestant: { id: RED, name: team.name ?? '' },
        how: 'joined',
        status: 'pending',
      },
    } satisfies Schemas['AcceptedInvite']);
  });
}

test('a team registers, invites someone who joins, is renamed, and is left', async ({
  page: carol,
  context,
}) => {
  const dave = await context.newPage();
  const team = redTeam();
  await stubTeams(carol, CAROL, team);
  await stubTeams(dave, DAVE, team);
  const entryOf = (page: Page) => page.getByRole('region', { name: 'Your entry' });
  await carol.goto('/contests/acme/spring');

  await carol.getByRole('textbox', { name: 'Team name' }).fill('Red');
  await carol.getByRole('button', { name: 'Register the team' }).click();
  await expect(entryOf(carol)).toContainText('Your team is not complete yet');

  const inviting = carol.getByRole('form', { name: 'Invite someone to your team' });
  const invite = async () => {
    await inviting.getByRole('textbox').fill('dave');
    await inviting.getByRole('button', { name: 'Invite' }).click();
    await expect(inviting.getByRole('status')).toContainText('Invited dave.');
  };
  await invite();
  await carol.getByRole('button', { name: 'Withdraw the invite for dave' }).click();
  await expect(
    carol.getByRole('list', { name: 'Invited, not joined yet' }),
  ).toHaveCount(0);
  await dave.goto('/contests/acme/spring');
  await expect(dave.getByRole('button', { name: 'Register the team' })).toBeVisible();
  await expect(dave.getByRole('button', { name: 'Join Red' })).toHaveCount(0);

  await invite();
  await dave.reload();
  await dave.getByRole('button', { name: 'Join Red' }).click();
  const members = (of: Page) =>
    of.getByRole('list', { name: 'Members' }).getByRole('listitem');
  await expect(members(dave)).toHaveText([/^carol/, /^dave.*You/]);

  await dave.getByRole('button', { name: 'Edit the team’s name' }).click();
  const naming = dave.getByRole('form', { name: 'Rename your team' });
  await naming.getByRole('textbox', { name: 'Team name' }).fill('Crimson');
  await naming.getByRole('button', { name: 'Save' }).click();
  await expect(naming).toHaveCount(0);
  await carol.reload();
  await expect(entryOf(carol)).toContainText('Crimson');
  await expect(members(carol)).toHaveCount(2);

  await dave.getByRole('button', { name: 'Leave the team' }).click();
  const leaving = dave.getByRole('dialog', { name: 'Leave Crimson?' });
  await expect(leaving).toContainText('You lose access to the team’s submissions');
  await leaving.getByRole('button', { name: 'Leave' }).click();
  await expect(dave.getByRole('button', { name: 'Register the team' })).toBeVisible();
  expect(team.members).toEqual([CAROL]);
});

test('an admin invites, changes a role and removes one', async ({ page }) => {
  const state = organiserState();
  state.orgMade = true;
  await stubOrganiserApi(page, state);
  const holders: Schemas['Holder'][] = [CAROL, DAVE].map((user) => ({
    at_names: { org: 'acme', contest: 'spring', task: null },
    may_change: true,
    role: 'observer',
    user,
  }));
  const invites: Schemas['Invite'][] = [];
  await page.route(`**${SPRING}/roles**`, (route) => {
    const request = route.request();
    if (request.method() === 'GET') return json(route, holders);
    if (request.method() === 'POST') {
      const { username, role } = request.postDataJSON() as Schemas['GrantRequest'];
      const holder = holders.find(({ user }) => user.username === username);
      if (holder !== undefined) holder.role = role;
    } else {
      const id = Number(new URL(request.url()).pathname.split('/').at(-1));
      holders.splice(
        holders.findIndex(({ user }) => user.id === id),
        1,
      );
    }
    return route.fulfill({ status: 204 });
  });
  await page.route(`**${SPRING}/invites**`, (route) => {
    const request = route.request();
    if (request.method() === 'GET') return json(route, invites);
    const [made] = invites;
    if (made !== undefined) {
      made.status = 'withdrawn';
      made.decided_at = '2026-09-29T10:01:00Z';
      return json(route, made);
    }
    const { email, grants } = request.postDataJSON() as Schemas['InviteRequest'];
    const invite = inviteOf({
      where: { org: 'acme', contest: 'spring', task: null },
      username: null,
      email: email ?? null,
      grants,
      expires_at: '2026-10-13T10:00:00Z',
    });
    invites.push(invite);
    return json(route, invite, 201);
  });
  await page.goto('/orgs/acme/contests/spring/organisers');
  const table = page.getByRole('table', { name: 'Contest organisers' });
  const carol = table.getByRole('row', { name: /^carol/ });

  await carol.getByRole('button', { name: 'Change role of carol' }).click();
  const changing = carol.getByRole('form', { name: 'Change role of carol' });
  await changing.getByRole('radio', { name: 'Manager' }).check();
  await changing.getByRole('button', { name: 'Save' }).click();
  await expect(changing).toHaveCount(0);
  await expect(carol.getByRole('cell', { name: 'Manager' })).toBeVisible();

  await table.getByRole('button', { name: 'Remove dave' }).click();
  const removing = page.getByRole('dialog', { name: 'Remove dave’s role?' });
  await removing.getByRole('button', { name: 'Remove' }).click();
  await expect(removing).toHaveCount(0);
  await expect(table.getByRole('row', { name: /^dave/ })).toHaveCount(0);
  expect(holders).toMatchObject([{ role: 'manager', user: CAROL }]);

  const form = page.getByRole('form', { name: 'Invite someone' });
  await form.getByRole('textbox').fill('erin@example.org');
  await form.getByRole('radio', { name: 'Observer' }).check();
  await form.getByRole('button', { name: 'Invite' }).click();
  const erin = page
    .getByRole('table', { name: 'Invites' })
    .getByRole('row', { name: /^erin@example\.org/ });
  await expect(erin).toContainText('Observer');
  await erin
    .getByRole('button', { name: 'Withdraw the invite for erin@example.org' })
    .click();
  await expect(erin).toContainText('Withdrawn');
});

test('an invite’s link opens it, and accepting gives the role', async ({ page }) => {
  await stubContestantApi(page, true);
  await signedInAs(page, DAVE);
  const invite = inviteOf({
    where: { org: 'acme', contest: 'spring', task: null },
    username: 'dave',
    expires_at: '2026-10-13T10:00:00Z',
  });
  await page.route('**/api/v1/me/invites', (route) =>
    json(route, invite.status === 'pending' ? [invite] : []),
  );
  await page.route('**/api/v1/me/invites/open', (route) => {
    expect(route.request().postDataJSON()).toEqual({ token: 'mailed-token' });
    return json(route, invite);
  });
  await page.route('**/api/v1/me/invites/*/accept', (route) => {
    invite.status = 'accepted';
    return json(route, { invite, entered: null } satisfies Schemas['AcceptedInvite']);
  });
  await page.goto('/invites#mailed-token');
  // The token is out of the address before anything can carry it further.
  await expect(page).toHaveURL(/\/invites$/);

  await page
    .getByRole('button', { name: 'Accept: The manager role at Spring 2026' })
    .click();
  await expect(page.getByText('You are now a manager at Spring 2026.')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Open Spring 2026' })).toHaveAttribute(
    'href',
    '/orgs/acme/contests/spring',
  );
});

test('an admin removes a machine, once asked', async ({ page }) => {
  const state = organiserState();
  state.orgMade = true;
  await stubOrganiserApi(page, state);
  const machines = ['Lab PC 1', 'Lab PC 2'].map((name, at): Schemas['OrgMachine'] => ({
    id: at + 1,
    name,
    online: true,
    kind: 'strict',
    spec: null,
    problem: null,
    update: null,
  }));
  await page.route('**/api/v1/orgs/acme/machines', (route) => json(route, machines));
  await page.route('**/api/v1/orgs/acme/machines/*', (route) => {
    const id = Number(route.request().url().split('/').at(-1));
    machines.splice(
      machines.findIndex((machine) => machine.id === id),
      1,
    );
    return route.fulfill({ status: 204 });
  });
  await page.goto('/orgs/acme/machines');
  const second = page.getByRole('row', { name: /^Lab PC 2/ });
  await second.getByRole('button', { name: 'Remove' }).click();
  const removing = page.getByRole('dialog', { name: 'Remove Lab PC 2?' });
  await expect(removing).toContainText('It stops taking this org’s gradings at once.');
  await removing.getByRole('button', { name: 'Remove' }).click();
  await expect(second).toHaveCount(0);
  await expect(page.getByRole('row', { name: /^Lab PC 1/ })).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

/** Carol's account page, signed in here and on a phone, and where signing out leads. */
async function stubAccount(page: Page) {
  await stubContestantApi(page, true);
  const session = (id: string, current: boolean, agent: string) => ({
    id,
    current,
    user_agent: agent,
    created_at: '2026-09-28T10:00:00Z',
    last_seen_at: '2026-09-29T10:00:00Z',
  });
  const state = {
    sessions: [
      session('here', true, 'Mozilla/5.0 (Macintosh) Firefox/140.0'),
      session('phone', false, 'Mozilla/5.0 (iPhone) Safari/605.1'),
    ] satisfies Schemas['SessionInfo'][],
    ended: [] as string[],
  };
  await page.route('**/api/v1/me/sessions', (route) => {
    if (route.request().method() === 'GET') return json(route, state.sessions);
    state.ended.push('everywhere');
    return route.fulfill({ status: 204 });
  });
  await page.route('**/api/v1/me/sessions/*', (route) => {
    const id = route.request().url().split('/').at(-1) ?? '';
    state.ended.push(id);
    state.sessions = state.sessions.filter((one) => one.id !== id);
    return route.fulfill({ status: 204 });
  });
  await page.route('**/api/v1/auth/logout', (route) => {
    state.ended.push('menu');
    return route.fulfill({ status: 204 });
  });
  await page.route('http://forgejo.localhost:8080/**', (route) =>
    route.fulfill({ contentType: 'text/html', body: 'Signed out of Forgejo' }),
  );
  return state;
}

const SIGNED_OUT = 'http://forgejo.localhost:8080/-/sign-out';

test('one signs out on another device, and then everywhere', async ({ page }) => {
  const state = await stubAccount(page);
  await page.goto('/account');
  await page.getByRole('button', { name: 'Sign out there' }).click();
  await expect(page.getByRole('button', { name: 'Sign out there' })).toHaveCount(0);
  await expect(page.getByText('This device')).toBeVisible();

  await page.getByRole('button', { name: 'Sign out everywhere' }).click();
  await expect(page).toHaveURL(SIGNED_OUT);
  expect(state.ended).toEqual(['phone', 'everywhere']);
});

test('one signs out from the account menu', async ({ page }) => {
  const state = await stubAccount(page);
  await page.goto('/account');
  await page.getByRole('button', { name: 'Account menu' }).click();
  await page.getByRole('menuitem', { name: 'Sign out' }).click();
  await expect(page).toHaveURL(SIGNED_OUT);
  expect(state.ended).toEqual(['menu']);
});

test('deleting an account says what stands in the way, and then goes', async ({
  page,
}) => {
  await stubAccount(page);
  let tries = 0;
  await page.route('**/api/v1/me', (route) => {
    if (route.request().method() !== 'DELETE') return route.fallback();
    tries += 1;
    return tries === 1
      ? refuse(route, 409, 'workflow_owner', 'You own workflows tasks may use.', {
          workflows: ['carol/checker'],
        })
      : route.fulfill({ status: 204 });
  });
  await page.goto('/account');
  await page.getByRole('button', { name: 'Delete account' }).click();
  const asking = page.getByRole('dialog', { name: 'Delete your account?' });
  await expect(asking).toContainText('This cannot be undone.');
  await asking.getByRole('button', { name: 'Delete account' }).click();
  await expect(asking).toContainText('Couldn’t delete the account');
  await expect(asking.getByRole('listitem')).toHaveText('carol/checker');

  await asking.getByRole('button', { name: 'Delete account' }).click();
  await expect(page).toHaveURL(SIGNED_OUT);
});
