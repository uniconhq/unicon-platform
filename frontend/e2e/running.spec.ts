import { expect, test, type Page } from '@playwright/test';
import type { components } from '../src/api/schema';
import { asksFirst, json, refuse } from './answers';
import { stubContestantApi } from './contestant-api';
import { stubLive } from './live';
import { organiserState, stubOrganiserApi } from './organiser-api';

type Schemas = components['schemas'];

/**
 * An organiser runs a contest that has started, by real clicks: releases a
 * task's results and takes them back, ends the freeze, decides who enters and
 * gives extra time, tells everyone something, and grades again what went
 * wrong. The API is stubbed.
 */
const SPRING = '/api/v1/orgs/acme/contests/spring';
const SUM = `${SPRING}/tasks/sum`;
const PAGES = '/orgs/acme/contests/spring';

async function organise(page: Page) {
  const state = organiserState();
  state.orgMade = true;
  await stubOrganiserApi(page, state);
  return state;
}

test('a manager releases a task’s results, and takes them back', async ({ page }) => {
  const state = await organise(page);
  const turn = (action: Schemas['ResultsAction']['action']) => {
    const { history } = state.results;
    state.results = {
      released: action === 'released',
      history: [
        ...history,
        {
          action,
          at: `2026-10-02T0${String(history.length)}:00:00Z`,
          by: 7,
          by_name: 'kenny',
        },
      ],
    };
    return state.results;
  };
  await page.route(`**${SUM}/results/release`, (route) =>
    asksFirst(route, 'Score becomes visible to contestants.', () => turn('released')),
  );
  await page.route(`**${SUM}/results/hide`, (route) =>
    asksFirst(route, 'Contestants may have read it.', () => turn('hidden_again')),
  );
  await page.goto(`${PAGES}/tasks/sum/settings`);
  await expect(page.getByText('Results are not released.')).toBeVisible();

  const release = page.getByRole('button', { name: 'Release results' });
  await release.click();
  const releasing = page.getByRole('dialog', { name: 'Release results' });
  await expect(releasing).toContainText('Score becomes visible to contestants.');
  await releasing.getByRole('button', { name: 'Cancel' }).click();
  await expect(releasing).toHaveCount(0);
  expect(state.results.released).toBe(false);

  await release.click();
  await releasing.getByRole('button', { name: 'Release results' }).click();
  await expect(page.getByText('Results are released.')).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);

  await page.getByRole('button', { name: 'Take back' }).click();
  const hiding = page.getByRole('dialog', { name: 'Take back' });
  await expect(hiding).toContainText('Contestants may have read it.');
  await hiding.getByRole('button', { name: 'Take back' }).click();
  await expect(page.getByText('Results are not released.')).toBeVisible();
  await expect(
    page.getByRole('list', { name: 'Results history' }).getByRole('listitem'),
  ).toHaveText([/^Released by kenny/, /^Taken back by kenny/]);
});

test('a manager ends the freeze, once asked', async ({ page }) => {
  await organise(page);
  const freeze: Schemas['FreezeState'] = {
    from: '2026-09-29T09:00:00Z',
    until: 'organisers',
    active: true,
    ended_at: null,
    ended_by: null,
    ended_by_name: null,
  };
  await page.route(`**${SPRING}/freeze`, (route) => json(route, freeze));
  await page.route(`**${SPRING}/freeze/end`, (route) =>
    asksFirst(route, 'Every row becomes visible to contestants.', () =>
      Object.assign(freeze, {
        active: false,
        ended_at: '2026-09-29T10:00:00Z',
        ended_by: 7,
        ended_by_name: 'kenny',
      }),
    ),
  );
  await page.goto(PAGES);
  await expect(
    page.getByText(/^Frozen since .* until a manager ends it/),
  ).toBeVisible();

  await page.getByRole('button', { name: 'End the freeze now' }).click();
  const ending = page.getByRole('dialog', { name: 'End the freeze now' });
  await expect(ending).toContainText('Every row becomes visible to contestants.');
  await ending.getByRole('button', { name: 'End the freeze now' }).click();

  await expect(ending).toHaveCount(0);
  await expect(page.getByText(/^The freeze ended .* by kenny\.$/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'End the freeze now' })).toHaveCount(0);
});

/** `username` alone in a contestant, signed up and waiting. */
function waiting(id: number, username: string): Schemas['OrganisedContestant'] {
  return {
    id: `0e000000-0000-4000-8000-0000000000${String(id)}`,
    name: null,
    display_name: username,
    status: 'pending',
    registered_at: '2026-09-28T09:00:00Z',
    decided_at: null,
    reason: null,
    invites: [],
    time_extension: 0,
    extension_tasks: null,
    submitted: false,
    complete: true,
    locked: false,
    members: [
      {
        user_id: id,
        user: {
          id,
          username,
          name: null,
          email: `${username}@example.org`,
          avatar_url: null,
        },
        way_kind: 'signup',
        way_name: null,
        joined_at: '2026-09-28T09:00:00Z',
      },
    ],
  };
}

test('a manager approves, rejects and removes contestants, and gives one extra time', async ({
  page,
}) => {
  await organise(page);
  const contestants = [waiting(20, 'carol'), waiting(21, 'dave')];
  await page.route(`**${SPRING}/organise/contestants**`, (route) => {
    const [, id, change] =
      /\/contestants\/([^/]+)\/(\w+)$/.exec(new URL(route.request().url()).pathname) ??
      [];
    const contestant = contestants.find((found) => found.id === id);
    if (contestant === undefined) return json(route, contestants);
    const body = route.request().postDataJSON() as {
      reason?: string;
      seconds?: number;
      tasks?: string[] | null;
    } | null;
    if (change === 'approve') contestant.status = 'approved';
    if (change === 'remove') contestant.status = 'removed';
    if (change === 'reopen')
      Object.assign(contestant, { status: 'pending', reason: null });
    if (change === 'reject')
      Object.assign(contestant, { status: 'rejected', reason: body?.reason });
    if (change === 'extension')
      Object.assign(contestant, {
        time_extension: body?.seconds,
        extension_tasks: body?.tasks,
      });
    return json(route, contestant);
  });
  await page.goto(PAGES);
  await page.getByRole('link', { name: 'Contestants', exact: true }).click();

  const rowOf = (email: string) =>
    page.getByRole('row').filter({ has: page.getByText(email, { exact: true }) });
  const carol = rowOf('carol@example.org');
  const dave = rowOf('dave@example.org');
  await carol.getByRole('button', { name: 'Approve carol' }).click();
  await expect(carol).toContainText('Approved');

  await dave.getByRole('button', { name: 'Reject dave' }).click();
  const why = dave.getByRole('form', { name: 'Reject dave' });
  await why.getByRole('textbox', { name: 'Reason' }).fill('Only NUS students');
  await why.getByRole('button', { name: 'Reject' }).click();
  await expect(dave).toContainText('Only NUS students');
  await dave.getByRole('button', { name: 'Undo the rejection of dave' }).click();
  await expect(dave.getByRole('button', { name: 'Approve dave' })).toBeVisible();
  await expect(dave).not.toContainText('Only NUS students');

  await carol.getByRole('button', { name: 'Change the extra time of carol' }).click();
  const manage = page.getByRole('dialog', { name: 'carol: extra time' });
  await manage.getByRole('textbox', { name: 'Extra minutes' }).fill('30');
  await manage.getByRole('checkbox', { name: 'On every task' }).uncheck();
  await manage.getByRole('checkbox', { name: 'sum' }).check();
  await manage.getByRole('button', { name: 'Save the extra time' }).click();
  await expect(manage.getByRole('status')).toHaveText('The extra time is saved.');
  await manage.getByRole('button', { name: 'Close' }).click();
  await expect(carol).toContainText('30 min on sum');

  await carol.getByRole('button', { name: 'Remove carol' }).click();
  const removing = page.getByRole('dialog', { name: 'Remove carol?' });
  await expect(removing).toContainText('What was submitted stays');
  await removing.getByRole('button', { name: 'Remove' }).click();
  await expect(removing).toHaveCount(0);
  await expect(carol).toContainText('Removed');
  await expect(carol.getByRole('button', { name: 'Remove carol' })).toHaveCount(0);
});

test('an announcement reaches a contestant’s open page, and goes once it is closed', async ({
  page,
  context,
}) => {
  await organise(page);
  const contestant = await context.newPage();
  const seen = await stubContestantApi(contestant, true);
  seen.registered = true;
  const tell = await stubLive(contestant);
  const posted: Schemas['Announcement'][] = [];
  const show = () => {
    seen.announcements = posted.filter((announcement) => !announcement.closed);
    tell('announcement');
  };
  await page.route(`**${SPRING}/announcements**`, (route) => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === 'GET') return json(route, posted);
    const [announcement] = posted;
    if (announcement !== undefined) {
      announcement.closed = path.endsWith('/close');
      show();
      return json(route, announcement);
    }
    const { title, body } = route
      .request()
      .postDataJSON() as Schemas['AnnouncementRequest'];
    const made: Schemas['Announcement'] = {
      where: { org: 'acme', contest: 'spring', task: null },
      number: 1,
      title,
      body,
      posted_at: '2026-09-29T10:00:00Z',
      closed: false,
      answers_question: false,
      answers: null,
    };
    posted.push(made);
    show();
    return json(route, made, 201);
  });
  await contestant.goto('/contests/acme/spring');
  await expect(contestant.getByText('No announcements yet.')).toBeVisible();

  await page.goto(`${PAGES}/announcements`);
  const post = page.getByRole('form', { name: 'Post announcement' });
  await post.getByRole('textbox', { name: 'Title' }).fill('Rooms');
  await post.getByRole('textbox', { name: 'Text' }).fill('We meet in B1.');
  await post.getByRole('button', { name: 'Post announcement' }).click();
  await expect(page.getByRole('list', { name: 'Announcements' })).toContainText(
    'We meet in B1.',
  );
  await expect(post.getByRole('textbox', { name: 'Title' })).toHaveValue('');
  await expect(contestant.getByText('We meet in B1.')).toBeVisible();

  await page.getByRole('button', { name: 'Close Rooms' }).click();
  const closing = page.getByRole('dialog', { name: 'Close this announcement?' });
  await closing.getByRole('button', { name: 'Close it' }).click();
  await expect(page.getByRole('button', { name: 'Reopen Rooms' })).toBeVisible();
  await expect(contestant.getByText('We meet in B1.')).toHaveCount(0);

  await page.getByRole('button', { name: 'Reopen Rooms' }).click();
  await expect(contestant.getByText('We meet in B1.')).toBeVisible();
});

/** Carol's `number`th submission to sum, its last grading in `status`. */
function graded(
  number: number,
  status: Schemas['GradingStatus'],
  retry: string | null,
): Schemas['FeedEntry'] {
  return {
    task: 'sum',
    label: 'A',
    may_manage: true,
    by: {
      contestant: '0e000000-0000-4000-8000-000000000020',
      contestant_name: null,
      user_id: 20,
      username: 'carol',
    },
    may: { retry, score_again: null, cancel: null },
    grading: {
      id: `9d2f0c1e-0000-4000-8000-00000000000${String(number)}`,
      attempt: 1,
      automatic: false,
      cancel_reason: null,
      change: null,
      dispatched_at: '2026-09-29T09:30:00Z',
      error: status === 'system_error' ? 'The machine went away.' : null,
      finished_at: '2026-09-29T09:31:00Z',
      last_good: null,
      latest: true,
      limit: null,
      publication: 1,
      queued_at: '2026-09-29T09:30:00Z',
      regrade: null,
      retry_limit: null,
      scored: true,
      started_at: '2026-09-29T09:30:00Z',
      status,
      submission_number: number,
      submitted_at: '2026-09-29T09:30:00Z',
      submitted_by: 20,
    },
  };
}

test('a manager retries, scores again and cancels a grading, and rejudges the task', async ({
  page,
}) => {
  await organise(page);
  const feed = [graded(2, 'system_error', null), graded(1, 'done', null)];
  const asked: string[] = [];
  await page.route(`**${SUM}/gradings`, (route) => json(route, feed));
  await page.route(`**${SUM}/gradings/*/*`, (route) => {
    const [, id, action] =
      /\/gradings\/([^/]+)\/([\w-]+)$/.exec(new URL(route.request().url()).pathname) ??
      [];
    const entry = feed.find((found) => found.grading.id === id);
    if (entry === undefined || action === undefined) return route.fallback();
    asked.push(`${action} ${String(entry.grading.submission_number)}`);
    if (action === 'cancel') {
      const { reason } = route.request().postDataJSON() as { reason: string };
      Object.assign(entry.grading, { status: 'cancelled', cancel_reason: reason });
    } else entry.grading.status = 'queued';
    return json(route, entry.grading);
  });
  await page.route(`**${SUM}/rejudge`, (route) => {
    asked.push('rejudge');
    return json(route, {
      cancelled: 0,
      left_running: 0,
      over_limit: 0,
      publication: 1,
      queued: 2,
      regrade: null,
    } satisfies Schemas['Rejudged']);
  });
  await page.goto(`${PAGES}/tasks/sum/gradings`);
  const table = page.getByRole('table', { name: 'Gradings' });
  const second = table.getByRole('row', { name: /Submission 2/ });

  await second.getByRole('button', { name: /^Retry / }).click();
  const retrying = page.getByRole('dialog', { name: 'Grade submission 2 again?' });
  await expect(retrying).toContainText('runs again on the same version of the task');
  await retrying.getByRole('button', { name: 'Not now' }).click();
  await expect(retrying).toHaveCount(0);
  expect(asked).toEqual([]);
  await second.getByRole('button', { name: /^Retry / }).click();
  await retrying.getByRole('button', { name: 'Grade it again' }).click();
  await expect(second).toContainText('Not sent to a machine yet');

  await table
    .getByRole('row', { name: /Submission 1/ })
    .getByRole('button', { name: /^Score .* again$/ })
    .click();
  const scoring = page.getByRole('dialog', { name: 'Score submission 1 again?' });
  await scoring.getByRole('button', { name: 'Score it again' }).click();
  await expect(scoring).toHaveCount(0);

  await second.getByRole('button', { name: /^Cancel / }).click();
  const cancelling = page.getByRole('dialog', { name: 'Cancel submission 2?' });
  const cancel = cancelling.getByRole('button', { name: 'Cancel the submission' });
  await expect(cancel).toBeDisabled();
  await cancelling
    .getByRole('textbox', { name: 'What the contestant reads' })
    .fill('It broke the machine.');
  await cancel.click();
  await expect(second).toContainText('It broke the machine.');

  await page.getByRole('button', { name: 'Rejudge' }).click();
  const rejudging = page.getByRole('dialog', { name: /^Grade every submission to / });
  await rejudging.getByRole('button', { name: 'Rejudge' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'rejudged' })).toContainText(
    '2 attempts queued',
  );
  expect(asked).toEqual(['retry 2', 'score-again 1', 'cancel 2', 'rejudge']);
});

test('a refused retry says why in its question', async ({ page }) => {
  await organise(page);
  await page.route(`**${SUM}/gradings`, (route) =>
    json(route, [graded(1, 'system_error', null)]),
  );
  await page.route(`**${SUM}/gradings/*/retry`, (route) =>
    refuse(route, 409, 'wrong_status', 'It is being graded already.'),
  );
  await page.goto(`${PAGES}/tasks/sum/gradings`);
  await page.getByRole('button', { name: /^Retry / }).click();
  const retrying = page.getByRole('dialog', { name: 'Grade submission 1 again?' });
  await retrying.getByRole('button', { name: 'Grade it again' }).click();
  await expect(retrying.getByRole('alert')).toContainText('Couldn’t retry');
});
