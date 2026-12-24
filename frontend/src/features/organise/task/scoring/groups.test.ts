import { describe, expect, it } from 'vitest';
import { declared, requestOf } from '@/test/task-values';
import { readTask, type RunsValues } from '../task-values';
import { inGroup, runRows, ticksOf, withTick, type ScoreGroup } from './groups';

describe('group ticks on the runs', () => {
  const runs = (inputs: string[], rows: Record<string, string>[]): RunsValues => ({
    inputs,
    rows: rows.map((cells) => ({ cells })),
  });
  const table = (given: RunsValues) => ({
    inputs: given.inputs,
    rows: runRows(given, []),
  });
  const none: ScoreGroup = {
    key: 'g',
    name: 'small',
    picks: {},
    none: true,
  };
  it('calls the one run every submission makes while no input repeats', () => {
    expect(runRows(runs([], []), [])).toEqual([
      { id: '0', title: 'The one run', cells: {} },
    ]);
  });
  it('makes one run a test, named from its files and values', () => {
    expect(
      runRows(
        runs(
          ['input', 'seed'],
          [
            { input: 'small/1.in', seed: '1' },
            { input: '', seed: '' },
          ],
        ),
        [],
      ),
    ).toEqual([
      { id: '0', title: 'small/1.in, 1', cells: { input: 'small/1.in', seed: '1' } },
      { id: '1', title: 'No files or values yet', cells: { input: '', seed: '' } },
    ]);
  });
  it('names a contestant’s part as the Runs card does', () => {
    const doc = requestOf(`
inputs:
  route: {contestant: {parts: [{}, {title: Big grid}]}}
runs:
  - {input: a.in, route: 2}
`);
    const values = readTask(doc, [
      declared('input', 'file'),
      declared('route', 'file'),
    ]);
    expect(runRows(values.runs, values.inputs).map((run) => run.title)).toEqual([
      'a.in, Part 2: Big grid',
    ]);
  });
  it('picks by a contestant’s part, by its number', () => {
    const given = table(
      runs(
        ['input', 'route'],
        [
          { input: 'a.in', route: '1' },
          { input: 'a.in', route: '2' },
        ],
      ),
    );
    const picked = withTick(none, given, 1, true, given.rows);
    expect(picked.picks).toEqual({ route: ['2'] });
    expect(ticksOf(picked, given)).toEqual([false, true]);
  });
  it('keeps a named all-runs group explicit for the saved format', () => {
    const given = table(
      runs(['input'], [{ input: 'small/1.in' }, { input: 'small/2.in' }]),
    );
    const one = withTick(none, given, 0, true, given.rows);
    const all = withTick(one, given, 1, true, given.rows);
    expect(all.picks).toEqual({ input: ['small/1.in', 'small/2.in'] });
    expect(all.none).toBe(false);
    expect(ticksOf(all, given)).toEqual([true, true]);
  });
  it('keeps equal input values together when the file cannot distinguish rows', () => {
    const given = table(
      runs(
        ['input', 'answer'],
        [
          { input: '1', answer: 'a' },
          { input: '2', answer: 'b' },
          { input: '1', answer: 'b' },
        ],
      ),
    );
    const first = withTick(none, given, 0, true, given.rows);
    const next = withTick(first, given, 1, true, given.rows);
    expect(ticksOf(next, given)).toEqual([true, true, true]);
    expect(next.none).toBe(false);
    expect(ticksOf(withTick(next, given, 2, false, given.rows), given)[2]).toBe(false);
    expect(given.rows.filter((run) => inGroup(run, next))).toHaveLength(3);
  });
});
