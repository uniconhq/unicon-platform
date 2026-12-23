import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { delay, http, HttpResponse } from 'msw';
import { expectNoWordsWhileSent } from '@/test/sending';
import { formatDateTime } from '@/lib/time';
import { expectAskedToLeave, expectLeavesAtOnce } from '@/test/leave';
import { renderApp } from '@/test/render';
import type { RoleName } from '@/api/types';
import { listedContests, orgMay } from '@/test/may';
import { problem, server, signedIn, signedInAs } from '@/test/server';
import { ORG_API, contestList, contests, listAndCreate } from '@/test/organiser';
import { passTimeUntil, withFakeTimers } from '@/test/timers';

describe('the org page', () => {
  it('lists the contests, each linking to its page', async () => {
    server.use(signedIn, contestList);
    renderApp('/orgs/acme');

    const list = await screen.findByRole('list', { name: 'Contests' });
    const links = within(list).getAllByRole('link');
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      '/orgs/acme/contests/spring',
      '/orgs/acme/contests/autumn',
    ]);
    expect(screen.getByRole('heading', { name: 'acme', level: 1 })).toBeVisible();
  });

  it('says each contest’s state and dates as the list gives them, the soonest draft first', async () => {
    server.use(
      signedIn,
      http.get(`${ORG_API}/contests`, () =>
        HttpResponse.json([
          ...contests,
          { name: 'broken', state: null, start: null, end: null },
        ]),
      ),
    );
    renderApp('/orgs/acme');

    const list = await screen.findByRole('list', { name: 'Contests' });
    const rows = within(list).getAllByRole('listitem');
    expect(rows.map((row) => within(row).getByRole('link').textContent)).toEqual([
      'spring',
      'autumn',
      'broken',
    ]);
    expect(rows[0]).toHaveTextContent('Draft');
    expect(rows[0]).toHaveTextContent(
      `${formatDateTime('2026-10-01T09:00:00Z')} to ${formatDateTime('2026-10-01T14:00:00Z')}`,
    );
    expect(rows[2]).toHaveTextContent('Its settings cannot be read');
  });

  it('shows a skeleton while the contests load', async () => {
    server.use(
      signedIn,
      http.get(`${ORG_API}/contests`, async () => {
        await delay('infinite');
        return HttpResponse.json([]);
      }),
    );
    renderApp('/orgs/acme');

    const contests = await screen.findByRole('region', { name: 'Contests' });
    expect(
      within(contests).getByRole('status', { name: 'Loading' }),
    ).toBeInTheDocument();
  });

  it('says there are none yet rather than showing an empty box', async () => {
    server.use(
      signedIn,
      http.get(`${ORG_API}/contests`, () => HttpResponse.json([])),
    );
    renderApp('/orgs/acme');

    expect(await screen.findByText('No contests yet.')).toBeVisible();
    expect(screen.getByRole('button', { name: 'New contest' })).toBeVisible();
    expect(screen.queryByRole('form', { name: 'New contest' })).not.toBeInTheDocument();
  });

  it('opens the form from its button and closes it again on Cancel', async () => {
    server.use(signedIn, contestList);
    const user = userEvent.setup();
    renderApp('/orgs/acme');

    await user.click(await screen.findByRole('button', { name: 'New contest' }));
    const form = screen.getByRole('form', { name: 'New contest' });
    expect(within(form).getByRole('textbox', { name: /^Name/ })).toHaveFocus();
    expect(within(form).getByRole('button', { name: 'Create contest' })).toBeDisabled();

    await user.click(within(form).getByRole('button', { name: 'Cancel' }));
    expect(form).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New contest' })).toHaveFocus();
  });

  it('shows someone who organises only some of its contests the ones the server lists', async () => {
    server.use(
      http.get(`${ORG_API}/contests`, () =>
        HttpResponse.json(listedContests(null).filter(({ name }) => name === 'spring')),
      ),
      ...signedInAs(null),
    );
    renderApp('/orgs/acme');

    const own = await screen.findByRole('list', { name: 'Contests' });
    expect(within(own).getByRole('link', { name: 'spring' })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring',
    );
    expect(within(own).queryByRole('link', { name: 'autumn' })).toBeNull();
    expect(
      screen.queryByRole('button', { name: 'New contest' }),
    ).not.toBeInTheDocument();
  });

  describe('when the list fails', () => {
    withFakeTimers();

    it('offers to try again when the list failed for another reason', async () => {
      let broken = true;
      server.use(
        signedIn,
        http.get(`${ORG_API}/contests`, () =>
          broken ? problem(503, 'forgejo_unavailable') : HttpResponse.json(contests),
        ),
      );
      renderApp('/orgs/acme');

      // The client asks twice more before it shows the error, 0.3 s and then
      // 0.9 s later, on the fake clock.
      await passTimeUntil(() => screen.getByText('forgejo_unavailable detail'), {
        within: 10_000,
      });
      broken = false;
      await userEvent.click(screen.getByRole('button', { name: 'Try again' }));

      expect(await screen.findByRole('list', { name: 'Contests' })).toBeVisible();
    });
  });
});

describe("the org's display name and description", () => {
  const SEEN = {
    display_name: 'Acme Contests',
    description: 'Contests for Acme engineers.',
  };

  /** The org as Forgejo holds it, changed by each PATCH; `sent` holds each body. */
  function profileAt(
    answer?: (body: { seen: unknown }) => Response | undefined,
    held: RoleName | null = 'admin',
  ) {
    let profile: { display_name: string | null; description: string } = {
      display_name: 'Acme Contests',
      description: 'Contests for Acme engineers.',
    };
    const sent: unknown[] = [];
    server.use(
      http.get(ORG_API, () => HttpResponse.json({ ...profile, may: orgMay(held) })),
      http.patch(ORG_API, async ({ request }) => {
        const body = (await request.json()) as typeof profile & { seen: unknown };
        const refused = answer?.(body);
        if (refused !== undefined) return refused;
        sent.push(body);
        profile = {
          display_name: body.display_name === '' ? null : body.display_name,
          description: body.description,
        };
        return new HttpResponse(null, { status: 204 });
      }),
    );
    return sent;
  }

  it('shows them as Forgejo holds them', async () => {
    server.use(signedIn, contestList);
    profileAt();
    renderApp('/orgs/acme/settings');

    const fields = await screen.findByLabelText('About the org');
    expect(fields).toHaveTextContent('Display nameAcme Contests');
    expect(fields).toHaveTextContent('DescriptionContests for Acme engineers.');
  });

  it('lets an admin change both in place, and shows what Forgejo then holds', async () => {
    server.use(signedIn, contestList);
    const sent = profileAt();
    const user = userEvent.setup();
    renderApp('/orgs/acme/settings');

    await user.click(await screen.findByRole('button', { name: 'Edit' }));
    const form = screen.getByRole('form', { name: 'Edit the org' });
    const name = within(form).getByRole('textbox', { name: /^Display name/ });
    expect(name).toHaveFocus();
    expect(name).toHaveValue('Acme Contests');
    const description = within(form).getByRole('textbox', { name: /^Description/ });
    await user.clear(name);
    await user.type(name, '  Acme Cup ');
    await user.clear(description);
    await user.type(description, 'The yearly Acme cup.');
    await user.click(within(form).getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(form).not.toBeInTheDocument());
    expect(sent).toEqual([
      { display_name: 'Acme Cup', description: 'The yearly Acme cup.', seen: SEEN },
    ]);
    const fields = screen.getByLabelText('About the org');
    await waitFor(() => expect(fields).toHaveTextContent('Display nameAcme Cup'));
    expect(fields).toHaveTextContent('DescriptionThe yearly Acme cup.');
    expect(screen.getByRole('button', { name: 'Edit' })).toHaveFocus();
  });

  it('asks before leaving with changes not saved, and leaves at once after Cancel', async () => {
    server.use(signedIn, contestList);
    profileAt();
    const { router } = renderApp('/orgs/acme/settings');
    await userEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    await userEvent.type(screen.getByRole('textbox', { name: /^Description/ }), '!');

    await expectAskedToLeave(router, 'Your changes to the name and description');

    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await expectLeavesAtOnce(router);
  });

  it('sends an emptied display name, which leaves the org showing its name', async () => {
    server.use(signedIn, contestList);
    const sent = profileAt();
    const user = userEvent.setup();
    renderApp('/orgs/acme/settings');

    await user.click(await screen.findByRole('button', { name: 'Edit' }));
    await user.clear(screen.getByRole('textbox', { name: /^Display name/ }));
    await user.click(screen.getByRole('button', { name: 'Save' }));

    expect(
      await screen.findByText('Not set, so the org’s name is shown.'),
    ).toBeVisible();
    expect(sent).toEqual([
      { display_name: '', description: 'Contests for Acme engineers.', seen: SEEN },
    ]);
  });

  it('shows what someone else changed them to, and saves over it only on being told to', async () => {
    server.use(signedIn, contestList);
    const theirs = { display_name: null, description: 'Contests for all.' };
    const seen: unknown[] = [];
    const sent = profileAt((body) => {
      seen.push(body.seen);
      return seen.length === 1
        ? problem(409, 'org_changed', {
            detail: 'Someone changed them after you opened this page.',
            now: theirs,
          })
        : undefined;
    });
    renderApp('/orgs/acme/settings');
    await userEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    const form = screen.getByRole('form', { name: 'Edit the org' });
    const description = within(form).getByRole('textbox', { name: 'Description' });
    await userEvent.type(description, '!');
    await userEvent.click(within(form).getByRole('button', { name: 'Save' }));

    const changed = await within(form).findByRole('alert');
    expect(changed).toHaveTextContent(
      'Someone changed them after you opened this page.',
    );
    expect(within(changed).getByLabelText('Display name now')).toHaveValue('');
    expect(within(changed).getByLabelText('Description now')).toHaveValue(
      'Contests for all.',
    );
    expect(description).toHaveValue('Contests for Acme engineers.!');
    expect(sent).toEqual([]);

    await userEvent.click(
      within(form).getByRole('button', { name: 'Save yours over theirs' }),
    );
    await waitFor(() => expect(form).not.toBeInTheDocument());
    expect(seen).toEqual([SEEN, theirs]);
    expect(sent).toHaveLength(1);
  });

  it('takes no more words while the change is saved', async () => {
    server.use(signedIn, contestList);
    profileAt();
    server.use(http.patch(ORG_API, () => delay('infinite')));
    renderApp('/orgs/acme/settings');
    await userEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    const name = screen.getByRole('textbox', { name: /^Display name/ });
    await expectNoWordsWhileSent(
      screen.getByRole('textbox', { name: /^Description/ }),
      screen.getByRole('button', { name: 'Save' }),
    );
    await userEvent.type(name, '!');
    expect(name).toHaveValue('Acme Contests');
  });

  it('keeps the form with what was typed when the change is refused', async () => {
    server.use(signedIn, contestList);
    profileAt(() =>
      problem(403, 'forbidden', { detail: 'This needs the admin role at acme.' }),
    );
    const user = userEvent.setup();
    renderApp('/orgs/acme/settings');

    await user.click(await screen.findByRole('button', { name: 'Edit' }));
    const form = screen.getByRole('form', { name: 'Edit the org' });
    await user.type(within(form).getByRole('textbox', { name: /^Description/ }), '!');
    await user.click(within(form).getByRole('button', { name: 'Save' }));

    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'This needs the admin role at acme.',
    );
    expect(within(form).getByRole('textbox', { name: /^Description/ })).toHaveValue(
      'Contests for Acme engineers.!',
    );

    await user.click(within(form).getByRole('button', { name: 'Cancel' }));
    expect(form).not.toBeInTheDocument();
    expect(screen.getByLabelText('About the org')).toHaveTextContent(
      'Contests for Acme engineers.',
    );
  });

  it.each(['manager', 'observer'] as const)(
    'shows a %s both with no way to edit them',
    async (role) => {
      server.use(signedIn, contestList);
      profileAt(undefined, role);
      renderApp('/orgs/acme/settings');

      expect(await screen.findByLabelText('About the org')).toHaveTextContent(
        'Acme Contests',
      );
      expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
      expect(screen.getByText('Read only')).toBeVisible();
    },
  );

  it('shows them to an organiser of one of its contests alone', async () => {
    server.use(
      signedIn,
      http.get(`${ORG_API}/contests`, () =>
        HttpResponse.json(
          listedContests('admin').filter(({ name }) => name === 'spring'),
        ),
      ),
    );
    profileAt(undefined, null);
    renderApp('/orgs/acme/settings');

    const fields = await screen.findByLabelText('About the org');
    expect(fields).toHaveTextContent('Display nameAcme Contests');
    expect(fields).toHaveTextContent('DescriptionContests for Acme engineers.');
    expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
    expect(screen.getByText('Read only')).toBeVisible();
  });

  it("heads the org's page with them, and gives its admin a small Edit", async () => {
    server.use(signedIn, contestList);
    profileAt();
    renderApp('/orgs/acme');

    expect(
      await screen.findByRole('heading', { name: 'Acme Contests', level: 1 }),
    ).toBeVisible();
    expect(screen.getByText('Contests for Acme engineers.')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Edit the org' })).toHaveAttribute(
      'href',
      '/orgs/acme/settings',
    );
  });

  it.each(['manager', 'observer'] as const)(
    "heads the org's page with them, with no Edit for a %s",
    async (role) => {
      server.use(signedIn, contestList);
      profileAt(undefined, role);
      renderApp('/orgs/acme');

      expect(
        await screen.findByRole('heading', { name: 'Acme Contests', level: 1 }),
      ).toBeVisible();
      expect(screen.queryByRole('link', { name: 'Edit the org' })).toBeNull();
    },
  );
});

describe('creating a contest', () => {
  async function submitContest(name: string, title = '') {
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'New contest' }));
    const form = screen.getByRole('form', { name: 'New contest' });
    await user.type(within(form).getByRole('textbox', { name: /^Name/ }), name);
    if (title !== '') {
      await user.type(within(form).getByRole('textbox', { name: /^Title/ }), title);
    }
    await user.click(within(form).getByRole('button', { name: 'Create contest' }));
    return form;
  }

  it('sends the name and title, closes the form and lists the new contest', async () => {
    const { handlers, sent } = listAndCreate('/api/v1/orgs/acme/contests', contests);
    server.use(signedIn, ...handlers);
    renderApp('/orgs/acme');

    const form = await submitContest('summer', 'Summer Cup');

    const list = screen.getByRole('list', { name: 'Contests' });
    expect(await within(list).findByRole('link', { name: 'summer' })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/summer',
    );
    expect(sent).toEqual([{ name: 'summer', title: 'Summer Cup' }]);
    expect(form).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New contest' })).toHaveFocus();
  });

  it('sends no title when none was given', async () => {
    const { handlers, sent } = listAndCreate('/api/v1/orgs/acme/contests', contests);
    server.use(signedIn, ...handlers);
    renderApp('/orgs/acme');

    await submitContest('summer');

    expect(await screen.findByRole('button', { name: 'New contest' })).toBeVisible();
    expect(sent).toEqual([{ name: 'summer', title: null }]);
  });

  it('shows a refusal beside the form, keeping what was typed', async () => {
    server.use(
      ...signedInAs('manager'),
      contestList,
      http.post('/api/v1/orgs/acme/contests', () =>
        problem(409, 'conflict', { detail: 'The contest summer already exists.' }),
      ),
    );
    renderApp('/orgs/acme');

    const form = await submitContest('summer');

    expect(await within(form).findByRole('alert')).toHaveTextContent(
      'The contest summer already exists.',
    );
    expect(within(form).getByRole('textbox', { name: /^Name/ })).toHaveValue('summer');
  });

  it('offers no New contest to an observer, who may not make one', async () => {
    server.use(...signedInAs('observer'), contestList);
    renderApp('/orgs/acme');

    await screen.findByRole('list', { name: 'Contests' });
    expect(screen.queryByRole('button', { name: 'New contest' })).toBeNull();
  });
});
