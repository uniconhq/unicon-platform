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
it('starts a new row for a batch whose names a full row already has', () => {
  const rows = [{ cells: { input: 'samples/1.in', answer: 'samples/1.ans' } }];
  // The answers come first, as the system may list them.
  const names = ['1.ans', '2.ans', '1.in', '2.in'];
  const result = pairRunFiles(
    names.map((name) => new File([name], name)),
    { ...runs, rows },
    ['input', 'answer'],
  );
  expect(result.problems).toEqual([]);
  expect(result.runs.rows).toEqual([
    ...rows,
    { cells: { input: '1.in', answer: '1.ans' } },
    { cells: { input: '2.in', answer: '2.ans' } },
  ]);
  expect(result.pairs.map(({ file, row, input }) => [file.name, row, input])).toEqual([
    ['1.in', 1, 'input'],
    ['1.ans', 1, 'answer'],
    ['2.in', 2, 'input'],
    ['2.ans', 2, 'answer'],
  ]);
});
it('keeps a pair together when a row lacks one of its two files', () => {
  const rows = [{ cells: { input: 'samples/1.in', answer: '' } }];
  const result = pairRunFiles(
    [new File(['1'], '1.in'), new File(['2'], '1.ans')],
    { ...runs, rows },
    ['input', 'answer'],
  );
  expect(result.pairs.map((pair) => pair.row)).toEqual([1, 1]);
});
it('puts an answer sent alone beside the one input of its name without an answer', () => {
  const rows = [
    { cells: { input: 'runs/1/input/1.in', answer: 'runs/1/answer/1.ans' } },
    { cells: { input: 'runs/2/input/1.in', answer: '' } },
  ];
  const result = pairRunFiles([new File(['1'], '1.ans')], { ...runs, rows }, [
    'input',
    'answer',
  ]);
  expect(result.pairs.map((pair) => [pair.row, pair.input])).toEqual([[1, 'answer']]);
});
it('refuses two files of one name, whose answers it cannot tell apart', () => {
  const files = ['1.in', '1.in', '1.ans'].map((name) => new File([name], name));
  const result = pairRunFiles(files, runs, ['input', 'answer']);
  expect(result.problems).toEqual([
    'Two files fill the same cell: 1.in. Add one first, then the other.',
  ]);
});
it('gives each file a row of its own when the runs take one file', () => {
  const result = pairRunFiles(
    [new File(['1'], '1.in'), new File(['2'], '1.in')],
    { inputs: ['input'], rows: [{ cells: { input: 'samples/1.in' } }] },
    ['input'],
  );
  expect(result.problems).toEqual([]);
  expect(result.pairs.map((pair) => pair.row)).toEqual([1, 2]);
});
