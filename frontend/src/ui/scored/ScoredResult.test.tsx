import { describe, expect, it } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { formatExact } from '@/lib/exact';
import { renderWithProviders } from '@/test/render';
import { grading } from '@/test/contestant';
import { ApiError } from '@/api/problem';
import { uniconTokens } from '@/theme/theme';
import { ScoredResult } from './ScoredResult';

/** One graded run of classic, with the outputs it reported. */
function run(reports: { title: string; unit: string | null; number: string }[]) {
  return {
    group: 'main',
    place: 1,
    id: null,
    dropped: false,
    key: {},
    state: null,
    reports,
    outcomes: [],
    texts: {},
  };
}

describe('a run’s values', () => {
  it('names each by its title and unit, its number exact', () => {
    renderWithProviders(
      <ScoredResult
        grading={grading({
          status: 'graded',
          runs: [
            run([
              { title: 'Run time', unit: 'ms', number: '28' },
              { title: 'Memory used', unit: 'KB', number: '10420' },
            ]),
          ],
          once: { reports: { time_ms: '3' }, outcomes: {}, texts: {} },
        })}
      />,
    );

    const group = screen.getByRole('region', { name: 'Group main' });
    expect(
      within(group).getByRole('columnheader', { name: 'Run time (ms)' }),
    ).toBeVisible();
    expect(within(group).getByRole('cell', { name: '28' })).toBeVisible();
    expect(
      within(group).getByRole('columnheader', { name: 'Memory used (KB)' }),
    ).toBeVisible();
    expect(
      within(group).getByRole('cell', { name: formatExact('10420') }),
    ).toBeVisible();
    expect(screen.getByLabelText('Once')).toHaveTextContent('time_ms3');
  });

  it('says nothing while a submission still waits for its grading', () => {
    renderWithProviders(<ScoredResult grading={grading({ status: 'queued' })} />);
    expect(screen.queryByText('Submitted, results after the contest')).toBeNull();
    expect(screen.queryByLabelText('Values')).toBeNull();
  });
});

describe('a run task’s result', () => {
  it('shows values and each run by its key, with no penalty', () => {
    renderWithProviders(
      <ScoredResult
        grading={grading({
          status: 'graded',
          run_values: [
            {
              name: 'score',
              number: '10',
              text: null,
              outcome: null,
              waiting: false,
              self_reported: true,
              show: 'always',
              facts: null,
              runs: null,
              values: null,
              error: null,
            },
          ],
          runs: [
            {
              group: 'samples',
              place: 1,
              id: null,
              dropped: false,
              key: { grid: 'big.txt', seed: 2 },
              state: null,
              reports: [],
              outcomes: [],
              texts: {},
            },
          ],
        })}
      />,
    );

    expect(screen.getByRole('region', { name: 'Group samples' })).toHaveTextContent(
      'Run 1',
    );
    expect(screen.getByText('big.txt · seed 2')).toBeVisible();
    expect(screen.queryByRole('columnheader', { name: 'State' })).toBeNull();
    expect(screen.getByText('score').closest('div')).toHaveTextContent('10');
    expect(screen.queryByText(/penal/)).toBeNull();
    expect(screen.queryByText(/self-reported/)).toBeNull();
  });

  it('tells organisers why a value’s program gave no number, beside its blank', () => {
    renderWithProviders(
      <ScoredResult
        grading={grading({
          status: 'graded',
          run_values: [
            {
              name: 'mean',
              number: null,
              text: null,
              outcome: null,
              waiting: false,
              self_reported: false,
              show: null,
              facts: null,
              runs: null,
              values: null,
              error: 'The program of mean ended crashed.',
            },
          ],
        })}
      />,
    );

    expect(screen.getByText('mean').closest('div')).toHaveTextContent(
      '– The program of mean ended crashed.',
    );
  });

  it('shows a value giving an outcome’s word as its badge, in the colour it comes with', () => {
    renderWithProviders(
      <ScoredResult
        grading={grading({
          status: 'graded',
          run_values: [
            {
              name: 'first_verdict',
              number: null,
              text: null,
              outcome: { word: 'wrong_answer', colour: 'red' },
              waiting: false,
              self_reported: false,
              show: null,
              facts: null,
              runs: null,
              values: null,
              error: null,
            },
          ],
        })}
      />,
    );

    expect(
      within(screen.getByLabelText('Values'))
        .getByText('wrong_answer')
        .closest('.mantine-Badge-root'),
    ).toHaveStyle({ backgroundColor: uniconTokens.status.red.dark[0] });
  });

  it('says nothing is shown yet, and when it will be', () => {
    renderWithProviders(
      <ScoredResult
        grading={grading({
          status: 'submitted',
          reveal_at: '2026-09-29T12:00:00Z',
        })}
      />,
    );
    expect(screen.getByText('Submitted, results after the contest')).toBeVisible();
    expect(screen.getByText(/Results at /)).toBeVisible();
  });

  it('reads a text when it is opened', async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <ScoredResult
        grading={grading({
          status: 'graded',
          once: {
            reports: {},
            outcomes: {},
            texts: { log: { name: null, output: null } },
          },
          runs: [
            {
              group: 'samples',
              place: 1,
              id: null,
              dropped: false,
              key: {},
              state: null,
              reports: [],
              outcomes: [],
              texts: {},
            },
          ],
        })}
        readText={(ask) => {
          expect(ask).toEqual({ group: null, place: null, name: 'log', output: null });
          return Promise.resolve('Compiled cleanly.');
        }}
      />,
    );
    await user.click(screen.getByRole('button', { name: 'Show log' }));
    expect(screen.getByLabelText('log')).toHaveTextContent('Compiled cleanly.');
  });

  it('shows a run’s outcomes at once by their words, and opens a text by its name', async () => {
    const user = userEvent.setup();
    const asked: unknown[] = [];
    renderWithProviders(
      <ScoredResult
        grading={grading({
          status: 'graded',
          runs: [
            {
              ...run([]),
              group: 'samples',
              outcomes: [
                { title: 'verdict', word: 'wrong_answer', colour: 'red' },
                { title: 'How it ended', word: 'stopped', colour: 'grey' },
              ],
              texts: { detail: { name: null, output: null } },
            },
          ],
          once: {
            reports: {},
            outcomes: { built: { word: 'finished', colour: 'green' } },
            texts: {},
          },
        })}
        readText={(ask) => {
          asked.push(ask);
          return Promise.resolve('line 2 differs');
        }}
      />,
    );
    const samples = screen.getByRole('region', { name: 'Group samples' });
    expect(
      within(samples).getByRole('columnheader', { name: 'verdict' }),
    ).toBeVisible();
    expect(within(samples).getByRole('cell', { name: 'wrong_answer' })).toBeVisible();
    expect(
      within(samples).getByRole('columnheader', { name: 'How it ended' }),
    ).toBeVisible();
    expect(within(samples).getByRole('cell', { name: 'stopped' })).toBeVisible();
    expect(screen.getByLabelText('Once')).toHaveTextContent('builtfinished');
    await user.click(within(samples).getByRole('button', { name: 'Show detail' }));
    expect(await within(samples).findByLabelText('detail')).toHaveTextContent(
      'line 2 differs',
    );
    expect(asked).toEqual([
      { group: 'samples', place: 1, name: 'detail', output: null },
    ]);
  });

  it('shows when a value is shown, a dropped run, a skipped run and the facts', () => {
    renderWithProviders(
      <ScoredResult
        grading={{
          id: 'g',
          attempt: 1,
          status: 'done',
          reason: null,
          limit: null,
          once: { reports: {}, outcomes: {}, texts: {} },
          inputs: {},
          runs: [
            {
              group: 'all',
              place: 1,
              dropped: true,
              id: 'r',
              key: {},
              state: null,
              reports: [],
              outcomes: [],
              texts: {},
            },
            {
              group: 'all',
              place: 2,
              dropped: false,
              id: 's',
              key: {},
              state: 'skipped',
              reports: [],
              outcomes: [],
              texts: {},
            },
          ],
          run_values: [
            {
              name: 'score',
              number: '7.5',
              text: null,
              outcome: null,
              waiting: false,
              self_reported: false,
              show: 'after_release',
              facts: null,
              runs: null,
              values: null,
              error: null,
            },
          ],
          facts: { seconds_late: '0', seconds: '1.2' },
          compiled: 1,
        }}
      />,
    );
    expect(screen.getByText(/After release/)).toBeVisible();
    expect(screen.getByText('Dropped')).toBeVisible();
    expect(screen.getByRole('columnheader', { name: 'State' })).toBeVisible();
    expect(screen.getByText('NOT GIVEN')).toBeVisible();
    expect(screen.getByText('Seconds late').closest('div')).toHaveTextContent('0');
    expect(screen.getByText('Whether it compiled').closest('div')).toHaveTextContent(
      'Yes',
    );
  });

  it('says no when it did not compile, and names a fact it does not know in words', () => {
    renderWithProviders(
      <ScoredResult
        grading={{
          id: 'g',
          attempt: 1,
          status: 'done',
          reason: null,
          limit: null,
          once: { reports: {}, outcomes: {}, texts: {} },
          inputs: {},
          runs: [],
          run_values: [],
          facts: { compiled: '0', first_failed: '3' },
          compiled: 0,
        }}
      />,
    );
    expect(screen.getByText('Whether it compiled').closest('div')).toHaveTextContent(
      'No',
    );
    expect(screen.getByText('First failed').closest('div')).toHaveTextContent('3');
    expect(screen.queryByText('compiled')).toBeNull();
    expect(screen.queryByText('first_failed')).toBeNull();
  });
});

describe('what an entry of show names', () => {
  it('shows a run with only what its entry names', () => {
    renderWithProviders(
      <ScoredResult
        grading={grading({
          status: 'graded',
          runs: [{ ...run([]), group: 'samples', key: { seed: 2 } }],
        })}
      />,
    );
    const samples = screen.getByRole('region', { name: 'Group samples' });
    expect(samples).toHaveTextContent('Run 1seed 2');
    expect(
      within(samples)
        .getAllByRole('columnheader')
        .map((header) => header.textContent),
    ).toEqual(['Run', 'Input']);
    expect(screen.queryByLabelText('Inputs')).toBeNull();
  });

  it('shows the settings it names, and lists a shown file or folder when it is opened', async () => {
    const asked: unknown[] = [];
    renderWithProviders(
      <ScoredResult
        grading={grading({
          status: 'graded',
          inputs: { time_limit: 2, checker: { file: 'checker.py' } },
          runs: [
            {
              ...run([]),
              group: 'all',
              key: { tests: { folder: 'tests/big' } },
            },
          ],
        })}
        readFiles={(ask) => {
          asked.push(ask);
          return Promise.resolve(
            ask.group === null
              ? [{ path: null, download: '/-/downloads/checker' }]
              : [
                  { path: '1.in', download: '/-/downloads/big/1.in' },
                  { path: '2.in', download: '/-/downloads/big/2.in' },
                ],
          );
        }}
      />,
    );
    const inputs = screen.getByLabelText('Inputs');
    expect(inputs).toHaveTextContent('time_limit2');
    await userEvent.click(
      within(inputs).getByRole('button', { name: 'Files of checker' }),
    );
    expect(
      await within(inputs).findByRole('link', { name: 'checker.py' }),
    ).toHaveAttribute('href', '/-/downloads/checker');

    const all = screen.getByRole('region', { name: 'Group all' });
    expect(all).toHaveTextContent('big/');
    await userEvent.click(
      within(all).getByRole('button', { name: 'Files of tests, all Run 1' }),
    );
    expect(await within(all).findByRole('link', { name: '2.in' })).toHaveAttribute(
      'href',
      '/-/downloads/big/2.in',
    );
    expect(asked).toEqual([
      { group: null, place: null, name: 'checker' },
      { group: 'all', place: 1, name: 'tests' },
    ]);
  });
});

describe('a text opened from a result', () => {
  const withLog = (id: string) =>
    grading({
      id,
      status: 'graded',
      once: {
        reports: {},
        outcomes: {},
        texts: { log: { name: null, output: null } },
      },
    });

  it('goes once another grading is shown in its place, a retry as well as another submission', async () => {
    let log = 'first log';
    const readText = () => Promise.resolve(log);
    const { rerender } = renderWithProviders(
      <ScoredResult grading={withLog('g1')} readText={readText} />,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Show log' }));
    expect(await screen.findByText('first log')).toBeVisible();

    log = 'second log';
    rerender(<ScoredResult grading={withLog('g2')} readText={readText} />);
    expect(screen.queryByText('first log')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Show log' }));
    expect(await screen.findByText('second log')).toBeVisible();
  });

  it('says in the server’s words why it could not be read', async () => {
    renderWithProviders(
      <ScoredResult
        grading={withLog('g1')}
        readText={() =>
          Promise.reject(
            new ApiError({
              code: 'not_found',
              status: 404,
              title: 'Not found',
              detail: 'The log is no longer kept.',
            }),
          )
        }
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Show log' }));
    expect(await screen.findByText('The log is no longer kept.')).toBeVisible();
  });
});
