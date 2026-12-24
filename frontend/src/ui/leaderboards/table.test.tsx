import { describe, expect, it } from 'vitest';
import { MemoryRouter } from 'react-router';
import { screen, within } from '@testing-library/react';
import { cell, header, leaderboard, row } from '@/test/leaderboard';
import { renderWithProviders } from '@/test/render';
import { uniconTokens } from '@/theme/theme';
import { LeaderboardTable } from './table';

const open = (task: string, number: number) =>
  `/tasks/${task}?submission=${String(number)}`;

describe('a leaderboard table', () => {
  it('shares a place between ties and skips the next', () => {
    renderWithProviders(
      <LeaderboardTable
        leaderboard={leaderboard({
          rows: [
            row('ada', { place: 1, cells: [cell('points', { number: '10' })] }),
            row('bo', { place: 1, cells: [cell('points', { number: '10' })] }),
            row('cy', { place: 3, cells: [cell('points', { number: '4' })] }),
          ],
        })}
      />,
    );
    expect(placeOf('ada')).toHaveTextContent('1');
    expect(placeOf('bo')).toHaveTextContent('1');
    expect(placeOf('cy')).toHaveTextContent('3');
  });

  it.each([
    ['a sort key hidden from the reader', { dropped: ['penalty'] }],
    ['one that is not named to them', { dropped: [] }],
  ])('says the order is partial, with no places, for %s', (_, over) => {
    renderWithProviders(
      <LeaderboardTable
        leaderboard={leaderboard({
          ...over,
          rows: [row('ada', { cells: [cell('points', { number: '10' })] })],
        })}
      />,
    );
    expect(placeOf('ada')).toHaveTextContent('–');
    expect(screen.getByText('The order is partial.')).toBeVisible();
  });

  it.each([
    ['nobody has a number to be placed by yet', {}, null],
    ['no column orders it', { sort: [] }, '10'],
    [
      'each contestant sees their own row alone',
      { audience: { who: 'contestants', rows: 'own' } } as const,
      '10',
    ],
  ])('does not call the order partial where %s', (_, over, number) => {
    renderWithProviders(
      <LeaderboardTable
        leaderboard={leaderboard({
          ...over,
          rows: [row('ada', { cells: [cell('points', { number })] })],
        })}
      />,
    );
    expect(placeOf('ada')).toHaveTextContent('–');
    expect(screen.queryByText('The order is partial.')).toBeNull();
  });

  it('says since when it is frozen, and how many submissions of a row came after', () => {
    renderWithProviders(
      <LeaderboardTable
        leaderboard={leaderboard({
          frozen_from: '2030-10-01T13:00:00Z',
          rows: [
            row('ada', {
              place: 1,
              frozen: 3,
              cells: [cell('points', { number: '1' })],
            }),
          ],
        })}
      />,
    );
    expect(screen.getByRole('row', { name: /ada/ })).toHaveTextContent(
      '3 since the freeze',
    );
    expect(screen.getByText(/^Frozen since /)).toBeVisible();
  });

  it('hides a cell, and keeps bounds and a self-reported mark on the header', () => {
    renderWithProviders(
      <LeaderboardTable
        leaderboard={leaderboard({
          as_organiser: true,
          headers: [
            header('score', {
              at_least: '0',
              at_most: '100',
              self_reported: [{ task: 'islands', value: 'score' }],
            }),
          ],
          rows: [
            row('ada', {
              place: 1,
              cells: [cell('score', { number: '5', hidden: true })],
            }),
          ],
        })}
      />,
    );
    const heading = screen.getByRole('columnheader', { name: /score/ });
    expect(heading).toHaveTextContent('at least 0, at most 100');
    expect(heading).toHaveTextContent('Self-reported');
    const ada = screen.getByRole('row', { name: /ada/ });
    expect(ada).toHaveTextContent('–');
    expect(ada).not.toHaveTextContent('5');
    expect(ada).not.toHaveTextContent('Self-reported');
  });

  it('draws a cell giving an outcome’s word as its badge, in its colour', () => {
    renderWithProviders(
      <LeaderboardTable
        leaderboard={leaderboard({
          headers: [header('verdict')],
          sort: [],
          rows: [
            row('ada', {
              place: 1,
              cells: [
                cell('verdict', { outcome: { word: 'accepted', colour: 'green' } }),
              ],
            }),
          ],
        })}
      />,
    );
    expect(
      within(screen.getByRole('row', { name: /ada/ }))
        .getByText('accepted')
        .closest('.mantine-Badge-root'),
    ).toHaveStyle({ backgroundColor: uniconTokens.status.green.dark[0] });
  });

  it('shows no bounds where the server leaves them out, as it does for anyone but organisers', () => {
    renderWithProviders(
      <LeaderboardTable
        leaderboard={leaderboard({
          headers: [
            header('score', {
              at_least: null,
              at_most: null,
              self_reported: [{ task: 'sum', value: 'score' }],
            }),
          ],
          rows: [row('ada', { place: 1, cells: [cell('score', { number: '5' })] })],
        })}
      />,
    );
    const heading = screen.getByRole('columnheader', { name: /score/ });
    expect(heading).not.toHaveTextContent('at least');
    expect(heading).toHaveTextContent('Self-reported');
  });

  it('opens counted submissions and what is still grading only on a row that has them', () => {
    renderWithProviders(
      <MemoryRouter>
        <LeaderboardTable
          submissionTo={open}
          leaderboard={leaderboard({
            audience: { who: 'contestants', rows: 'own' },
            rows: [
              row('ada', {
                cells: [
                  cell('points', {
                    number: '62',
                    counted: [{ task: 'sum', number: 4 }],
                    waiting: [{ task: 'sum', number: 5 }],
                  }),
                ],
                grading: 2,
              }),
              row('bo', {
                place: 2,
                cells: [cell('points', { number: '10', counted: null, waiting: null })],
              }),
            ],
          })}
        />
      </MemoryRouter>,
    );
    expect(placeOf('ada')).toHaveTextContent('–');
    const ada = screen.getByRole('row', { name: /ada/ });
    expect(within(ada).getByRole('link', { name: 'Submission 4' })).toHaveAttribute(
      'href',
      '/tasks/sum?submission=4',
    );
    expect(
      within(ada).getByRole('link', { name: 'Submission 5, being checked' }),
    ).toBeVisible();
    expect(ada).toHaveTextContent('2 grading');
    expect(
      within(screen.getByRole('row', { name: /bo/ })).queryByRole('link'),
    ).toBeNull();
  });

  it('shows every row it is given, including one with no place after the placed rows', () => {
    renderWithProviders(
      <LeaderboardTable
        leaderboard={leaderboard({
          rows: [
            row('ada', { place: 1, cells: [cell('points', { number: '9' })] }),
            row('bo', { place: 1, cells: [cell('points', { number: '9' })] }),
            row('me', { cells: [cell('points', { number: '1' })] }),
          ],
        })}
      />,
    );
    expect(screen.getAllByRole('row')).toHaveLength(4);
    expect(placeOf('me')).toHaveTextContent('–');
  });

  it('formats the bounds organisers are told', () => {
    renderWithProviders(
      <LeaderboardTable
        leaderboard={leaderboard({
          as_organiser: true,
          headers: [header('points', { at_least: '0', at_most: '1000000' })],
        })}
      />,
    );
    expect(screen.getByText('at least 0, at most 1,000,000')).toBeVisible();
  });
});

function placeOf(name: string) {
  const cells = within(
    screen.getByRole('row', { name: new RegExp(name) }),
  ).getAllByRole('cell');
  const place = cells[0];
  if (place === undefined) throw new Error('no place');
  return place;
}
