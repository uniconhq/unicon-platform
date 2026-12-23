import { describe, expect, it } from 'vitest';
import { outputColumns, scopeOf, runInputColumns } from './formula-scope';

describe('the columns of a run', () => {
  it('hold each input set for each run, a number input a number and a text input text', () => {
    const columns = runInputColumns(
      ['seed', 'name', 'code'],
      [
        { id: 'seed', type: 'number' },
        { id: 'name', type: 'text' },
        { id: 'code', type: 'file' },
      ],
    );
    expect(columns.map((column) => [column.name, column.kind])).toEqual([
      ['seed', 'number'],
      ['name', 'text'],
    ]);
    const values = [
      { key: 'v', name: 'top', text: '', tree: null, built: '' },
      { key: 'w', name: 'first_name', text: '', tree: null, built: '' },
    ];
    const scope = scopeOf([], values, columns, { first_name: 'text' });
    expect(scope.each).toEqual(['all.seed', 'all.name']);
    expect(scope.texts).toEqual(['all.name', 'first_name']);
    expect(scope.fields).toEqual({ seed: 'number', name: 'text' });
  });

  it('uses the workflow’s text-values list for text outputs', () => {
    expect(
      outputColumns(
        { outputs: { log: { title: 'Compile log' }, time: { unit: 'ms' } } },
        ['log'],
      ).map((column) => column.kind),
    ).toEqual(['text', 'number']);
  });
});
