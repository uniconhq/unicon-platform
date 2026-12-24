import { describe, expect, it } from 'vitest';
import { specCatalogue } from '@/test/catalogue';
import { checked } from '@/test/formulas';
import { declared, requestOf } from '@/test/task-values';
import type { Values } from '../../shared/values';
import { readTask, writeTask } from '../task-values';
import type { ScoreGroup } from './groups';
import {
  readScoring,
  renamed,
  troublesOf,
  withAnswer,
  withLine,
  writeScoring,
} from './scoring-values';
import { renamedInShow } from './show';

const catalogue = specCatalogue();

/**
 * An `exec` value and Unicon's two shapes of weights (its
 * domain/blocks/check.py `_weights`): a repeated input's values as they
 * were given, a path and a number.
 */
const TASK = `name: Mean
scoring:
  values:
    spread: {block: exec, program: programs/mean/, language: python, over: {runs: all}}
    weighted: {block: count, over: {runs: all}, weights: {seed: {1: 2}}}
    by_file: {block: sum, over: {runs: all}, of: {run: [all, time_ms]}, weights: {input: {tests/7.in: 3}}}
`;

function open(text: string): Values {
  return requestOf(text);
}

describe('an exec value and weights', () => {
  it('read with the server’s line for each, and keep the stored tree while the line is so', () => {
    const doc = open(TASK);
    const read = readScoring(doc, {
      spread: { text: 'exec("programs/mean/", python, all)' },
      weighted: { text: 'count(all, weights: {seed: {1: 2}})' },
    });
    expect(read.scoreValues.map((value) => [value.text, value.built])).toEqual([
      ['exec("programs/mean/", python, all)', 'exec("programs/mean/", python, all)'],
      ['count(all, weights: {seed: {1: 2}})', 'count(all, weights: {seed: {1: 2}})'],
      ['', ''],
    ]);
    expect(read.scoreValues[1]?.tree).toEqual({
      block: 'count',
      over: { runs: 'all' },
      weights: { seed: { '1': '2' } },
    });
  });

  it('write back an edited line with the tree of the server’s answer for it, a weight’s key as text', () => {
    const doc = open(TASK);
    const before = readScoring(doc, {
      weighted: { text: 'count(all, weights: {seed: {1: 2}})' },
    });
    const text = 'count(all, weights: {seed: {1: 4}})';
    const answer = {
      text,
      at: 'here',
      tree: { block: 'count', over: { runs: 'all' }, weights: { seed: { '1': 4 } } },
      problems: [],
      kind: 'number' as const,
      words: null,
      names: [],
      kinds: {},
    };
    const after = {
      ...before,
      scoreValues: before.scoreValues.map((value) =>
        value.name === 'weighted' ? withAnswer(withLine(value, text), answer) : value,
      ),
    };
    writeScoring(doc, before, after);
    expect(doc['scoring']).toMatchObject({
      values: {
        spread: { program: 'programs/mean/', language: 'python' },
        weighted: { weights: { seed: { '1': 4 } } },
        by_file: { weights: { input: { 'tests/7.in': 3 } } },
      },
    });
  });
});

const CHECKED_TASK = `name: Sum
workflow: unicon/checked@v1
inputs:
  code: {contestant: {label: Solution}}
  n: {contestant: {label: N}}
  strict: {contestant: {label: Strict}}
  mode: {contestant: {label: Mode}}
checks:
  - submit: {code: solutions/ok.py, n: 5, strict: true, mode: "7"}
    expect: {score: 1}
`;

describe('a check', () => {
  it('writes each input it gives as the type the input declares', () => {
    const doc = open(CHECKED_TASK);
    const values = readTask(doc, [
      declared('code', 'file'),
      declared('n', 'number'),
      declared('strict', 'boolean'),
      declared('mode', 'text'),
    ]);
    const [check] = values.checks;
    if (check === undefined) throw new Error('no check');
    writeTask(
      doc,
      values,
      {
        ...values,
        checks: [{ ...check, submit: { ...check.submit, n: '6', strict: 'false' } }],
      },
      { admin: false },
    );
    expect(doc['checks']).toEqual([
      {
        submit: { code: 'solutions/ok.py', n: 6, strict: false, mode: '7' },
        expect: { score: 1 },
      },
    ]);
  });
});

/** The server's answer for `text` at the place `at`, with the plainest tree. */
function plainAnswer(text: string, at: string) {
  return { ...checked(text), text, at };
}

describe('a value’s line', () => {
  it('empties, rather than springing back to the formula read', () => {
    const doc = open(TASK);
    const [spread] = readScoring(doc).scoreValues;
    if (spread === undefined) throw new Error('no value');
    const emptied = withLine(spread, '');
    expect(emptied.tree).toBeNull();
    expect(emptied.text).toBe('');
    expect(emptied.built).toBe('');
  });

  it('keeps its tree until the server answers for the line as it stands', () => {
    const value = { key: 'v', name: 'total', text: '1', tree: '1', built: '1' };
    const edited = withLine(value, '2 + 2');
    expect(edited.tree).toBe('1');
    const answer = (
      text: string,
      at = 'here',
      tree: unknown = { block: 'add', of: [2, 2] },
    ) => ({
      text,
      at,
      tree,
      problems: [],
      kind: 'number' as const,
      words: null,
      names: [],
      kinds: {},
    });
    expect(withAnswer(edited, answer('2 +'))).toBe(edited);
    const built = withAnswer(edited, answer('2 + 2'));
    expect(built).toEqual({
      ...edited,
      tree: { block: 'add', of: ['2', '2'] },
      built: '2 + 2',
      at: 'here',
    });
    expect(withAnswer(built, answer('2 + 2', 'here', 9))).toBe(built);
    // Its tree depends on its place too: one checked elsewhere is taken again.
    expect(withAnswer(built, answer('2 + 2', 'there', 9))).toMatchObject({
      tree: '9',
      at: 'there',
    });
  });

  it('keeps the tree it was read with wherever it is checked, until it is edited', () => {
    const value = { key: 'v', name: 'total', text: '1', tree: '1', built: '1' };
    expect(withAnswer(value, plainAnswer('1', 'there'))).toBe(value);
  });
});

describe('renaming a value', () => {
  it('renames only where a formula reads the value, not a column or a text of that name', () => {
    const line =
      'score + sum(all.score) + first(all).score + if(otherwise(1, 0), 1, 0)';
    const text = `${line} + count(all, all.name == "score")`;
    const total = { key: 't', name: 'total', text, tree: '1', built: text };
    const next = renamed(
      [{ key: 's', name: 'points', text: '1', tree: '1', built: '1' }, total],
      'score',
      'points',
      catalogue,
    );
    expect(next?.[1]?.text).toBe(
      'points + sum(all.score) + first(all).score + if(otherwise(1, 0), 1, 0) + ' +
        'count(all, all.name == "score")',
    );
    // Its line is edited, so its tree waits for the server's check of it.
    expect(next?.[1]?.built).toBe(text);
    expect(next?.[0]?.text).toBe('1');
  });
});

describe('a scoring write', () => {
  it('renames a value where it stands, and renames it in show', () => {
    const doc = open(
      [
        'name: Mean',
        'scoring:',
        '  values:',
        '    score: 1',
        '    extra: 2',
        '  show:',
        '    always:',
        '      values: [score]',
        '',
      ].join('\n'),
    );
    const before = readScoring(doc);
    const after = {
      ...before,
      scoreValues: before.scoreValues.map((value) =>
        value.name === 'score' ? { ...value, name: 'points' } : value,
      ),
      show: renamedInShow(before.show, 'values', 'score', 'points'),
    };
    writeScoring(doc, before, after);
    expect(doc['scoring']).toEqual({
      values: { points: 1, extra: 2 },
      show: { always: { values: ['points'] } },
    });
  });

  it('renames a chain of values, a to b and b to c where c is removed, each where it stands', () => {
    const doc = open(
      [
        'name: Mean',
        'scoring:',
        '  values:',
        '    a: 1',
        '    b: 2',
        '    c: 3',
        '',
      ].join('\n'),
    );
    const before = readScoring(doc);
    const names: Record<string, string> = { a: 'b', b: 'c' };
    const after = {
      ...before,
      scoreValues: [
        ...before.scoreValues
          .filter((value) => value.name !== 'c')
          .map((value) => ({ ...value, name: names[value.name] ?? value.name })),
      ],
    };
    writeScoring(doc, before, after);
    expect(doc['scoring']).toEqual({ values: { b: 1, c: 2 } });
  });

  it('sends a group or value with no name, a value with no formula and a group that picks nothing, for the server to refuse', () => {
    const doc = open(
      ['name: Mean', 'scoring:', '  values:', '    a: 1', ''].join('\n'),
    );
    const before = readScoring(doc);
    const groups: ScoreGroup[] = [
      { key: 'g1', name: '', picks: { seed: ['1'] }, none: false },
      { key: 'g2', name: 'empty', picks: {}, none: true },
    ];
    const after = {
      ...before,
      scoreGroups: groups,
      scoreValues: [
        ...before.scoreValues,
        { key: 'v1', name: 'b', text: '', tree: null, built: '' },
        { key: 'v2', name: '', text: '3', tree: '3', built: '3' },
      ],
    };
    writeScoring(doc, before, after);
    expect(doc['scoring']).toEqual({
      groups: { '': { seed: 1 }, empty: {} },
      values: { a: 1, b: null, '': 3 },
    });
  });
});

describe('what the server said of a group or a value', () => {
  it('stands by the group or value it names, a value’s formula problems marked on the formula instead', () => {
    const groups: ScoreGroup[] = [{ key: 'g1', name: '', picks: {}, none: true }];
    const values = [
      { key: 'v1', name: 'a', text: '1', tree: '1', built: '1' },
      { key: 'v2', name: 'b', text: '1', tree: '1', built: '1' },
    ];
    const troubles = troublesOf(groups, values, [
      { path: ['scoring', 'groups', ''], message: 'Give the group a name.' },
      { path: ['scoring', 'values', 'a'], message: 'a is listed twice.' },
      { path: ['scoring', 'values', 'b', 'of'], message: 'Not a number.' },
    ]);
    expect([...troubles]).toEqual([
      ['g1', 'Give the group a name.'],
      ['v1', 'a is listed twice.'],
    ]);
  });
});

const TYPED_TASK = `name: Typed
workflow: unicon/checked@v1
inputs:
  code: {contestant: {label: Solution}}
runs:
  - {seed: 1, name: "1"}
  - {seed: 2, name: x}
scoring:
  groups:
    small: {seed: 1}
    two: {seed: [1, 2]}
    named: {name: "1"}
  values:
    total: {block: sum, over: {runs: all}, of: {run: [all, seed]}, weights: {name: {"1": 2}}}
    tries: {block: count, over: {runs: all}, weights: {seed: {1: 2}}}
    medal: {block: if, test: {value: total}, then: {text: "1"}, else: {text: "0"}}
    other: 1
checks:
  - submit: {code: ok.py}
    expect: {total: 3, medal: "1"}
`;

describe('a write of picks, weights and what a check expects', () => {
  it('writes each as the type its input declares, or its value gives, a weight’s key as text', () => {
    const doc = open(TYPED_TASK);
    const values = readTask(doc, [
      declared('code', 'file'),
      declared('seed', 'number'),
      declared('name', 'text'),
    ]);
    const [check] = values.checks;
    if (check === undefined) throw new Error('no check');
    writeTask(
      doc,
      values,
      {
        ...values,
        scoreValues: values.scoreValues.map((value) =>
          value.name === 'other' ? { ...value, tree: '2' } : value,
        ),
        checks: [
          {
            ...check,
            values: [
              { name: 'total', expected: '4' },
              { name: 'medal', expected: '0' },
            ],
          },
        ],
      },
      { admin: false, texts: new Set(['medal']) },
    );
    expect(doc['scoring']).toMatchObject({
      groups: { small: { seed: 1 }, two: { seed: [1, 2] }, named: { name: '1' } },
      values: {
        total: { weights: { name: { '1': 2 } } },
        tries: { weights: { seed: { '1': 2 } } },
        other: 2,
      },
    });
    expect(doc['checks']).toEqual([
      { submit: { code: 'ok.py' }, expect: { total: 4, medal: '0' } },
    ]);
  });
});

it('writes a group’s pick by a contestant’s part as its number', () => {
  const doc = open(`name: Tour
workflow: unicon/tour@v1
inputs:
  route: {contestant: {parts: [{}, {}]}}
runs:
  - {route: 1}
  - {route: 2}
`);
  const values = readTask(doc, [declared('route', 'file')]);
  writeTask(
    doc,
    values,
    {
      ...values,
      scoreGroups: [{ key: 'g', name: 'big', picks: { route: ['2'] }, none: false }],
    },
    { admin: false },
  );
  expect(doc['scoring']).toMatchObject({ groups: { big: { route: 2 } } });
  expect(doc['runs']).toEqual([{ route: 1 }, { route: 2 }]);
});
