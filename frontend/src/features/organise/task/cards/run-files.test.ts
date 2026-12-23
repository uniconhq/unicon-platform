import { expect, it } from 'vitest';
import { pairRunFiles } from './run-files';
import { emptyRow } from '../input-edits';
const runs = { inputs: ['input', 'answer'], rows: [emptyRow(['input', 'answer'])] };
it('pairs 1.in with 1.ans in one row', () => {
  const input = new File(['1'], '1.in');
  const answer = new File(['2'], '1.ans');
  const result = pairRunFiles([input, answer], runs, ['input', 'answer']);
  expect(result.problems).toEqual([]);
  expect(result.runs.rows).toHaveLength(1);
  expect(result.pairs.map((pair) => [pair.row, pair.input])).toEqual([
    [0, 'input'],
    [0, 'answer'],
  ]);
});
it('fills the run whose saved files have the same names', () => {
  const rows = ['1', '2'].map((name) => ({
    cells: { input: `runs/${name}/input/${name}.in`, answer: '' },
  }));
  const result = pairRunFiles(
    [new File(['2'], '2.ans'), new File(['1'], '1.ans')],
    { ...runs, rows },
    ['input', 'answer'],
  );
  expect(result.runs.rows).toHaveLength(2);
  expect(result.pairs.map((pair) => [pair.row, pair.input])).toEqual([
    [1, 'answer'],
    [0, 'answer'],
  ]);
});
it('starts a new run when several runs have files of the same names', () => {
  const rows = ['1', '2'].map((name) => ({
    cells: { input: `runs/${name}/input/a.in`, answer: `runs/${name}/answer/a.ans` },
  }));
  const result = pairRunFiles([new File(['1'], 'a.in')], { ...runs, rows }, [
    'input',
    'answer',
  ]);
  expect(result.pairs.map((pair) => pair.row)).toEqual([2]);
});
it('refuses ambiguous files before changing the table', () => {
  const result = pairRunFiles([new File(['1'], '1.xyz')], runs, ['input', 'answer']);
  expect(result.problems).toEqual(['No column matches 1.xyz.']);
});
it('starts a new row on part 1 of an input given in parts', () => {
  const parted = { inputs: ['input', 'route'], rows: [] };
  const result = pairRunFiles([new File(['1'], '1.in')], parted, ['input'], ['route']);
  expect(result.runs.rows).toEqual([{ cells: { input: '1.in', route: '1' } }]);
});
