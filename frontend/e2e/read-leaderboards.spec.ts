import { expect, test, type Page, type Route } from '@playwright/test';
import type { components } from '../src/api/schema';

type Schemas = components['schemas'];

/**
 * A contestant reads the gradebook, one row and no place, and ICPC while a
 * freeze is on. The API is stubbed.
 */

const CONTESTANT = '0e000000-0000-4000-8000-000000000007';

const GRADEBOOK = {
  key: 'gradebook',
  title: 'Gradebook',
  audience: { who: 'contestants', rows: 'own' },
  headers: [
    {
      name: 'points',
      decimals: null,
      at_least: null,
      at_most: '100',
      self_reported: [],
    },
  ],
  sort: [{ column: 'points', way: 'desc' }],
  dropped: [],
  as_organiser: false,
  frozen_from: null,
  rows: [
    {
      place: null,
      grading: null,
      frozen: 0,
      contestant: { id: CONTESTANT, name: 'carol' },
      cells: [
        {
          column: 'points',
          number: '62',
          text: null,
          outcome: null,
          hidden: false,
          counted: [{ task: 'sum', number: 4 }],
          waiting: null,
        },
      ],
    },
  ],
} satisfies Schemas['Leaderboard'];

const ICPC = {
  key: 'icpc',
  title: 'ICPC',
  audience: { who: 'everyone', rows: 'all' },
  headers: [
    { name: 'solved', decimals: 0, at_least: null, at_most: null, self_reported: [] },
  ],
  sort: [{ column: 'solved', way: 'desc' }],
  dropped: [],
  as_organiser: false,
  frozen_from: '2030-10-01T13:00:00Z',
  rows: [
    {
      place: 1,
      grading: null,
      frozen: 3,
      contestant: { id: CONTESTANT, name: 'carol' },
      cells: [
        {
          column: 'solved',
          number: '1',
          text: null,
          outcome: null,
          hidden: false,
          counted: null,
          waiting: null,
        },
      ],
    },
  ],
} satisfies Schemas['Leaderboard'];

function json(route: Route, body: unknown) {
  return route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });
}

async function stub(page: Page) {
  await page.route('**/api/v1/**', (route) => {
    if (route.request().method() === 'GET') return json(route, []);
    return route.fulfill({ status: 404, body: route.request().url() });
  });
  await page.route('**/api/v1/time', (route) =>
    json(route, { now: '2026-10-25T00:00:00Z' } satisfies Schemas['ServerTime']),
  );
  await page.route('**/api/v1/me', (route) =>
    json(route, {
      user: {
        id: 20,
        username: 'carol',
        name: 'Carol',
        avatar_url: null,
        email: 'carol@example.org',
      },
      roles: [],
      orgs: [],
      contests: [],
      tasks: [],
      workflow_owners: ['carol'],
      degraded: false,
    } satisfies Schemas['Me']),
  );
  await page.route('**/api/v1/orgs/acme/contests/spring/leaderboards', (route) =>
    json(route, [GRADEBOOK, ICPC]),
  );
}

test('a contestant reads the gradebook and ICPC during a freeze', async ({ page }) => {
  await stub(page);
  await page.goto('/contests/acme/spring/leaderboards');

  const gradebook = page.getByRole('table', { name: 'Gradebook' });
  await expect(gradebook).toBeVisible();
  await expect(gradebook.getByRole('row', { name: /carol/ })).toContainText('62');
  await expect(gradebook.getByRole('cell').first()).toHaveText('–');
  await expect(gradebook.getByRole('link', { name: 'Submission 4' })).toHaveAttribute(
    'href',
    '/contests/acme/spring/tasks/sum?submission=4',
  );

  const icpc = page.getByRole('table', { name: 'ICPC' });
  await expect(icpc.getByRole('row', { name: /carol/ })).toContainText(
    '3 since the freeze',
  );
  await expect(page.getByText(/^Frozen since /)).toBeVisible();
});

test('on a phone a leaderboard of many columns scrolls, not the page', async ({
  page,
}) => {
  await stub(page);
  const names = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'solved', 'penalty'];
  const wide: Schemas['Leaderboard'] = {
    ...ICPC,
    headers: ICPC.headers.flatMap((header) =>
      names.map((name) => ({ ...header, name })),
    ),
    rows: ICPC.rows.map((row) => ({
      ...row,
      cells: row.cells.flatMap((cell) =>
        names.map((column) => ({ ...cell, column, number: '100' })),
      ),
    })),
  };
  await page.route('**/api/v1/orgs/acme/contests/spring/leaderboards', (route) =>
    json(route, [wide]),
  );
  await page.setViewportSize({ width: 375, height: 800 });
  await page.goto('/contests/acme/spring/leaderboards');

  const last = page.getByRole('columnheader', { name: 'penalty' });
  await expect(last).toBeAttached();
  expect(
    await page
      .locator('html')
      .evaluate((el: { scrollWidth: number }) => el.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport({ ratio: 1 });
});
