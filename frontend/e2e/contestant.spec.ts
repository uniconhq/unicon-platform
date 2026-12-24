import { expect, test } from '@playwright/test';
import { stubContestantApi } from './contestant-api';

/**
 * The contestant path against the dev server with the API stubbed, so it
 * needs no backend: a visitor finds a public contest on the landing page and
 * reads a released statement; signed in, they register, wait for an
 * organiser and land in the contest once approved,
 * with the time left, its tasks, where they stand on its leaderboard and the
 * way to ask a question, and the task's time left at its top, its limits
 * and the panel to submit from.
 */

test('a visitor finds a public contest and reads a released statement', async ({
  page,
}) => {
  await stubContestantApi(page, false);
  await page.goto('/');

  await page
    .getByRole('list', { name: 'Public contests' })
    .getByRole('link', { name: 'Spring 2026' })
    .click();
  await expect(page).toHaveURL(/\/contests\/acme\/spring$/);
  await expect(page.getByText('Sign in to register for this contest.')).toBeVisible();

  await page.getByRole('link', { name: 'Sum of Two' }).click();
  await expect(
    page.getByRole('heading', { name: 'A. Sum of Two', level: 1 }),
  ).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Sum', level: 2 })).toBeVisible();
  await expect(page.getByLabel('Limits')).toHaveCount(0);
});

test('a contestant registers, waits, is let in and reads the task', async ({
  page,
}) => {
  await page.clock.install();
  const state = await stubContestantApi(page, true);
  await page.goto('/');

  await page
    .getByRole('list', { name: 'Contests' })
    .getByRole('link', { name: 'Spring 2026' })
    .click();
  await expect(page.getByRole('timer', { name: 'Contest countdown' })).toContainText(
    'Contest ends in',
  );
  await page.getByRole('button', { name: 'Register' }).click();

  await expect(page.getByText('Your registration is waiting')).toBeVisible();
  expect(state.registered).toBe(true);
  // The page asks again every half a minute while it waits.
  await page.clock.fastForward(30_000);
  await expect(page.getByText('You are in')).toBeVisible();

  // In race order: the time left, then the tasks, the leaderboard and the way to ask.
  const tasks = page.getByRole('list', { name: 'Tasks' });
  await expect(tasks).toContainText('Closes in');
  // A contestant reads the points, not the most the column can show.
  await expect(tasks).toContainText('62');
  await expect(tasks).not.toContainText('/ 100');
  await expect(page.getByRole('table', { name: 'Gradebook' })).toBeVisible();
  await expect(
    page
      .getByRole('region', { name: 'Questions to the organisers' })
      .getByRole('link', { name: 'Ask a question' }),
  ).toBeVisible();

  await page.getByRole('link', { name: 'Sum of Two' }).click();
  await expect(page.getByRole('timer', { name: 'Task countdown' })).toContainText(
    'Closes in',
  );
  await expect(page.getByLabel('Limits')).toContainText('At most 1 in any 30 seconds');
  await expect(page.getByLabel('Limits')).toContainText('Closes');
  const form = page.getByRole('form', { name: 'Submit' });
  await expect(form).toBeVisible();
  await expect(form.getByText('language: python')).toBeVisible();
  await expect(
    page.getByText('You have not submitted to this task yet.'),
  ).toBeVisible();

  await page.getByRole('link', { name: 'Ask a question about this task' }).click();
  await expect(page).toHaveURL(/\/contests\/acme\/spring\/questions\?task=sum$/);
  await expect(
    page
      .getByRole('form', { name: 'Ask' })
      .getByRole('combobox', { name: 'About the task' }),
  ).toHaveValue('sum');
});
