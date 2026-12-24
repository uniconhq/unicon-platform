import { describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { screen, waitFor, within } from '@testing-library/react';
import { renderApp } from '@/test/render';
import { server, signedIn } from '@/test/server';
import { passTime, withFakeTimers } from '@/test/timers';

const PAGE = '/orgs/acme/contests/spring/tasks/sum/regrades/r1';

describe('a regrade', () => {
  it('shows a row moving and each changed submission', async () => {
    server.use(
      signedIn,
      http.get(
        '/api/v1/orgs/:org/contests/:contest/tasks/:task/regrades/:regrade',
        () =>
          HttpResponse.json({
            id: 'r1',
            cause: { kind: 'save', publication: 2 },
            publication: 2,
            total: 1,
            running: 0,
            failed: 0,
            unread: 0,
            more_changed: 0,
            changed: [
              {
                grading: 'g1',
                number: 4,
                contestant: { id: 'ada', name: 'ada' },
                values: [
                  {
                    name: 'points',
                    before: '1',
                    after: '2',
                    text_before: null,
                    text_after: null,
                    outcome_before: null,
                    outcome_after: null,
                    waiting: false,
                  },
                  {
                    name: 'verdict',
                    before: null,
                    after: null,
                    text_before: null,
                    text_after: null,
                    outcome_before: { word: 'wrong_answer', colour: 'red' },
                    outcome_after: { word: 'accepted', colour: 'green' },
                    waiting: false,
                  },
                ],
              },
            ],
            leaderboards: [
              {
                leaderboard: 'gradebook',
                title: 'Gradebook',
                unread: false,
                headers: [],
                sort: [],
                rows: [
                  {
                    contestant: { id: 'ada', name: 'ada' },
                    place_before: 3,
                    place_after: 1,
                    regrading: [],
                    cells: [
                      {
                        column: 'points',
                        before: '1',
                        after: '2',
                        text_before: null,
                        text_after: null,
                        outcome_before: null,
                        outcome_after: null,
                        waiting: [],
                      },
                      {
                        column: 'verdict',
                        before: null,
                        after: null,
                        text_before: null,
                        text_after: null,
                        outcome_before: { word: 'wrong_answer', colour: 'red' },
                        outcome_after: { word: 'accepted', colour: 'green' },
                        waiting: [],
                      },
                    ],
                  },
                ],
              },
            ],
          }),
      ),
    );
    renderApp(PAGE);
    expect(await screen.findByRole('table', { name: 'Gradebook' })).toHaveTextContent(
      'moved from 3 to 1',
    );
    expect(screen.getByRole('table', { name: 'Gradebook' })).toHaveTextContent(
      'points 1 → 2',
    );
    // An outcome word is drawn as its badge on each side.
    expect(screen.getByRole('table', { name: 'Gradebook' })).toHaveTextContent(
      'verdict wrong_answer → accepted',
    );
    const list = screen.getByRole('list', { name: 'Changed submissions' });
    expect(list).toHaveTextContent(
      'Submission 4 by ada points 1 → 2 verdict wrong_answer → accepted',
    );
    // A value giving an outcome is drawn as its badge on each side, as its cell is.
    expect(
      within(list).getByText('accepted').closest('.mantine-Badge-root'),
    ).not.toBeNull();
  });

  it('shows the changed values when the leaderboards are not given', async () => {
    server.use(
      signedIn,
      http.get(
        '/api/v1/orgs/:org/contests/:contest/tasks/:task/regrades/:regrade',
        () =>
          HttpResponse.json({
            id: 'r1',
            cause: { kind: 'save', publication: 2 },
            publication: 2,
            total: 1,
            running: 0,
            failed: 0,
            unread: 0,
            more_changed: 2,
            changed: [
              {
                grading: 'g1',
                number: 4,
                contestant: { id: 'ada', name: 'ada' },
                values: [
                  {
                    name: 'points',
                    before: '1',
                    after: '2',
                    text_before: null,
                    text_after: null,
                    outcome_before: null,
                    outcome_after: null,
                    waiting: false,
                  },
                ],
              },
            ],
            leaderboards: null,
          }),
      ),
    );
    renderApp(PAGE);
    const list = await screen.findByRole('list', { name: 'Changed submissions' });
    expect(list).toHaveTextContent('Submission 4 by ada points 1 → 2');
    expect(list).toHaveTextContent('2 more submissions changed.');
    expect(screen.queryByText('No leaderboard reads this task.')).toBeNull();
  });
});

describe('a regrade of two contestants’ submissions', () => {
  it('names whose each is, as both may have the same number, and says how many failed', async () => {
    const said = vi.spyOn(console, 'error');
    const values = (after: string) => [
      {
        name: 'points',
        before: '0',
        after,
        text_before: null,
        text_after: null,
        outcome_before: null,
        outcome_after: null,
        waiting: false,
      },
    ];
    const changed = [
      {
        grading: 'g1',
        number: 1,
        contestant: { id: 'ada', name: 'ada' },
        values: values('1'),
      },
      {
        grading: 'g2',
        number: 1,
        contestant: { id: 'bob', name: 'bob' },
        values: values('2'),
      },
    ];
    server.use(
      signedIn,
      http.get(
        '/api/v1/orgs/:org/contests/:contest/tasks/:task/regrades/:regrade',
        () =>
          HttpResponse.json({
            id: 'r1',
            cause: { kind: 'save', publication: 2 },
            publication: 2,
            total: 4,
            running: 0,
            failed: 2,
            unread: 0,
            more_changed: 0,
            changed,
            leaderboards: null,
          }),
      ),
    );
    renderApp(PAGE);
    const list = await screen.findByRole('list', { name: 'Changed submissions' });
    expect(
      within(list)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['Submission 1 by ada points 0 → 1', 'Submission 1 by bob points 0 → 2']);
    expect(screen.getByText('2 failed on Unicon’s side.')).toBeVisible();

    // React says so when two rows share a key.
    expect(said).not.toHaveBeenCalled();
  });
});

describe('a regrade still running', () => {
  withFakeTimers();

  it('moves on without the stream, read every minute', async () => {
    let reads = 0;
    server.use(
      signedIn,
      http.get(
        '/api/v1/orgs/:org/contests/:contest/tasks/:task/regrades/:regrade',
        () => {
          reads += 1;
          return HttpResponse.json({
            id: 'r1',
            cause: { kind: 'save', publication: 2 },
            publication: 2,
            total: 12,
            running: reads < 3 ? 12 : 0,
            failed: 0,
            unread: 0,
            more_changed: 0,
            changed: [],
            leaderboards: [],
          });
        },
      ),
    );
    renderApp(PAGE);
    expect(await screen.findByText('12 still running.')).toBeVisible();
    await passTime(60_000);
    await passTime(60_000);
    await waitFor(() => expect(screen.queryByText('12 still running.')).toBeNull());
  });
});
