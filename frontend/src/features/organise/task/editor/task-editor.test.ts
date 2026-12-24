import { describe, expect, it } from 'vitest';
import type { DeclaredInput, WorkflowForm } from '@/api/schema';
import { checked } from '@/test/formulas';
import { taskRequestOf } from '@/test/organiser';
import { declared, requestOf } from '@/test/task-values';
import type { StagedFile } from '../files/staged-files';
import type { PlannedChange } from '../files/planned';
import { givenBy } from '../input-edits';
import { inGroup, runRows } from '../scoring/groups';
import { withValueAt } from '../files/spots';
import type { TaskValues } from '../task-values';
import {
  opened,
  taskEditor,
  type OnServer,
  type TaskEditorEvent,
  type TaskEditorState,
} from './task-editor';

const SUM = `name: Sum
workflow: unicon/checked@v1
inputs: {checker: checker/checker.cpp, time_limit: 2}
`;

function form(workflow = 'unicon/checked@v1', inputs = INPUTS): WorkflowForm {
  return {
    workflow,
    problem: null,
    newer: null,
    inputs,
    yanked: null,
    text_values: [],
    value_words: {},
    limits: { max: 50, count: 1, per: 30 },
  };
}

const INPUTS: DeclaredInput[] = [
  declared('checker', 'file'),
  declared('time_limit', 'number'),
];

const onServer = (
  settings = SUM,
  token = 'read',
  asks: WorkflowForm | null = form(),
): OnServer => ({ request: taskRequestOf(requestOf(settings), token), form: asks });

const after = (state: TaskEditorState, ...events: TaskEditorEvent[]) =>
  events.reduce(taskEditor, state);

const edited = (change: Partial<TaskValues>): TaskEditorEvent => ({
  type: 'edited',
  change,
});

const CHECKER = { kind: 'input', input: 'checker' } as const;

function chosen(name: string, planned: PlannedChange[] = []): StagedFile {
  return {
    ...CHECKER,
    value: `checker/${name}`,
    was: 'checker/checker.cpp',
    planned: [{ path: `checker/${name}`, token: 'old', text: name }, ...planned],
    summary: name,
  };
}

/** A file chosen for the checker and read. */
const choose = (file: StagedFile): TaskEditorEvent[] => [
  { type: 'fileReading' },
  { type: 'fileStaged', spot: CHECKER, file },
];

const valueOf = (state: TaskEditorState, id: string) =>
  state.values.inputs.find((input) => input.id === id)?.value;

/** A save of the cards as they stand, answered. */
function saved(state: TaskEditorState, settings: string): TaskEditorEvent {
  return {
    type: 'saveSucceeded',
    attempt: {
      request: {
        request: requestOf(settings),
        read: state.base.request.request,
        token: state.base.request.token,
      },
      planned: state.files.flatMap((file) => file.planned),
      cards: state.values,
    },
  };
}

describe('the task moved on the server', () => {
  it('is taken at once while nothing is changed here', () => {
    const state = after(opened(onServer()), {
      type: 'serverMoved',
      server: onServer(SUM.replace('Sum', 'Total'), 'theirs'),
    });
    expect(state.values.name).toBe('Total');
    expect(state.base.request.token).toBe('theirs');
    expect(state.newer).toBeNull();
  });

  it('never replaces what is typed, and is saved over at the old token, for the save to say so', () => {
    const state = after(opened(onServer()), edited({ max: '20' }), {
      type: 'serverMoved',
      server: onServer(SUM.replace('Sum', 'Total'), 'theirs'),
    });
    expect(state.values).toMatchObject({ name: 'Sum', max: '20' });
    expect(state.base.request.token).toBe('read');
  });

  it('is taken once what was typed is undone or discarded', () => {
    const waiting = after(opened(onServer()), edited({ max: '20' }), {
      type: 'serverMoved',
      server: onServer(SUM.replace('Sum', 'Total'), 'theirs'),
    });
    for (const event of [edited({ max: '' }), { type: 'discarded' } as const])
      expect(after(waiting, event).values.name).toBe('Total');
  });

  it('with the same request gives its token and what its workflow says under what is typed', () => {
    const state = after(opened(onServer()), edited({ max: '20' }), {
      type: 'serverMoved',
      server: onServer(SUM, 'again', { ...form(), newer: 'v2' }),
    });
    expect(state.values.max).toBe('20');
    expect(state.base.request.token).toBe('again');
    expect(state.base.form?.newer).toBe('v2');
  });

  it('keeps the cards laid out as they were while its workflow no longer reads and something is typed', () => {
    const unread = after(opened(onServer()), edited({ max: '20' }), {
      type: 'serverMoved',
      server: onServer(SUM, 'again', null),
    });
    expect(unread.base.form).not.toBeNull();
    expect(after(unread, edited({ max: '' })).base.form).toBeNull();
  });

  it('waits for a file still being read', () => {
    const state = after(
      opened(onServer()),
      { type: 'fileReading' },
      {
        type: 'serverMoved',
        server: onServer(SUM.replace('Sum', 'Total'), 'theirs'),
      },
    );
    expect(state.values.name).toBe('Sum');
    expect(after(state, { type: 'fileUnread', error: 'gone' })).toMatchObject({
      values: { name: 'Total' },
    });
  });
});

describe('a save that went through', () => {
  const NAMED = SUM.replace('Sum', 'Mean');

  it('leaves nothing to save, and does not go back to what was read before it', () => {
    const typed = after(opened(onServer()), edited({ name: 'Mean' }), {
      type: 'serverMoved',
      server: onServer(SUM, 'read', null),
    });
    const state = after(typed, saved(typed, NAMED));
    expect(state.base.values.name).toBe('Mean');
    expect(state.values.name).toBe('Mean');
    const read = after(state, { type: 'serverMoved', server: onServer(NAMED, 'mine') });
    expect(read.base.request.token).toBe('mine');
  });

  it('leaves what was typed since as a change to what it wrote', () => {
    const typed = after(opened(onServer()), edited({ name: 'Mean' }));
    const state = after(typed, edited({ max: '20' }), saved(typed, NAMED), {
      type: 'serverMoved',
      server: onServer(NAMED, 'mine'),
    });
    expect(state.values).toMatchObject({ name: 'Mean', max: '20' });
    expect(state.base.values).toMatchObject({ name: 'Mean', max: '' });
    expect(state.base.request.token).toBe('mine');
  });

  it('lets the files it wrote go, and reads again those of one chosen since that it wrote over', () => {
    const first = after(opened(onServer()), ...choose(chosen('checker.cpp')));
    const again = { ...chosen('checker.cpp'), summary: 'the second' };
    again.planned = [{ path: 'checker/checker.cpp', token: 'old', text: 'second' }];
    const state = after(first, ...choose(again), saved(first, SUM));
    expect(state.files.map((file) => file.summary)).toEqual(['the second']);
    expect(state.rewritten).toEqual(['checker/checker.cpp']);

    const read = after(state, {
      type: 'filesMoved',
      moved: [{ path: 'checker/checker.cpp', now: 'mine' }],
      overwrite: new Set(state.rewritten),
    });
    expect(read.files[0]?.planned).toEqual([
      { path: 'checker/checker.cpp', token: 'mine', text: 'second' },
    ]);
    expect(read.rewritten).toEqual([]);
  });

  it('reads again the files it wrote of one that was still being read', () => {
    const first = after(opened(onServer()), ...choose(chosen('checker.cpp')));
    const state = after(first, { type: 'fileReading' }, saved(first, SUM), {
      type: 'fileStaged',
      spot: CHECKER,
      file: { ...chosen('checker.cpp'), summary: 'the second' },
    });
    expect(state.rewritten).toEqual(['checker/checker.cpp']);

    // Another file is chosen after it, with nothing written since.
    const later = after(
      state,
      { type: 'filesMoved', moved: [], overwrite: new Set() },
      ...choose(chosen('checker.cpp')),
    );
    expect(later.rewritten).toEqual([]);
  });

  it('made elsewhere on the page leaves what is typed and chosen here', () => {
    const typed = after(
      opened(onServer()),
      edited({ max: '20' }),
      ...choose(chosen('checker.py')),
    );
    const state = after(typed, { type: 'saveSucceeded', attempt: { planned: [] } });
    expect(state).toEqual(typed);
  });
});

describe('a file chosen', () => {
  it('is named by its spot, takes the place of one still waiting, and is put back by Undo', () => {
    const state = after(
      opened(onServer()),
      ...choose(chosen('a.py')),
      ...choose(chosen('b.py')),
    );
    expect(state.files.map((file) => file.value)).toEqual(['checker/b.py']);
    expect(valueOf(state, 'checker')).toBe('checker/b.py');
    const undone = after(state, { type: 'fileUndone', spot: CHECKER });
    expect(undone.files).toEqual([]);
    expect(valueOf(undone, 'checker')).toBe('checker/checker.cpp');
  });

  it('that could not be read says so until another is chosen', () => {
    const state = after(
      opened(onServer()),
      { type: 'fileReading' },
      { type: 'fileUnread', error: 'gone' },
    );
    expect(state).toMatchObject({ unread: 'gone', reading: 0 });
    expect(after(state, { type: 'fileReading' }).unread).toBeNull();
  });

  it('goes once no spot names it', () => {
    const cells = `${SUM}runs: [{input: a.in}, {input: b.in}]\n`;
    const spot = { kind: 'run', input: 'input', row: 1 } as const;
    const file = { ...chosen('c.in'), ...spot, value: 'runs/2/input/c.in' };
    const state = after(
      opened(onServer(cells)),
      { type: 'fileReading' },
      { type: 'fileStaged', spot, file },
    );
    expect(state.files).toHaveLength(1);
    const { runs } = state.values;
    expect(
      after(state, edited({ runs: { ...runs, rows: runs.rows.slice(0, 1) } })).files,
    ).toEqual([]);
  });

  it.each(['contestant', 'per-run'] as const)(
    'goes once its input is no longer a setting but %s, which names again what it did',
    (give) => {
      const waiting = after(opened(onServer()), ...choose(chosen('a.py')));
      const given = after(waiting, edited(givenBy(waiting.values, 'checker', give)));
      expect(given.files).toEqual([]);
      const back = after(given, edited(givenBy(given.values, 'checker', 'setting')));
      expect(back.files).toEqual([]);
      expect(valueOf(back, 'checker')).toBe('checker/checker.cpp');
    },
  );

  it('kept as someone else left it is no longer waiting', () => {
    const state = after(opened(onServer()), ...choose(chosen('checker.cpp')), {
      type: 'filesMoved',
      moved: [{ path: 'checker/checker.cpp', now: 'theirs' }],
      overwrite: new Set(),
    });
    expect(state.files).toEqual([]);
  });
});

describe('the groups as their runs change', () => {
  /** The task with `runs` and `groups`, each written as YAML. */
  const withGroups = (runs: string, groups: string) =>
    opened(
      onServer(`${SUM}runs: ${runs}
scoring: {groups: ${groups}, values: {}}
`),
    );
  /** Each group's runs, counted from 1, as the server matches its picks. */
  const runsOf = ({ values: { runs, inputs, scoreGroups } }: TaskEditorState) =>
    Object.fromEntries(
      scoreGroups.map((group) => [
        group.name,
        runRows(runs, inputs).flatMap((run, index) =>
          inGroup(run, group) ? [index + 1] : [],
        ),
      ]),
    );
  /** One cell of the runs typed as `value`, or, with several, through each. */
  const typed = (
    state: TaskEditorState,
    row: number,
    input: string,
    ...through: string[]
  ) =>
    through.reduce(
      (at, value) =>
        after(
          at,
          edited({
            runs: withValueAt(at.values, { kind: 'run', input, row: row - 1 }, value)
              .runs,
          }),
        ),
      state,
    );
  const FILES = '[{input: 1.in}, {input: 2.in}, {input: 3.in}]';
  const replaced = (state: TaskEditorState, row: number, value: string, was: string) =>
    after(
      state,
      { type: 'fileReading' },
      {
        type: 'fileStaged',
        spot: { kind: 'run', input: 'input', row: row - 1 },
        file: { ...chosen(value), kind: 'run', input: 'input', value, was },
      },
    );

  it('keep a run whose file is replaced, and once that is undone are as they were', () => {
    const start = withGroups(
      FILES,
      '{small: {input: [1.in, 2.in]}, large: {input: 3.in}}',
    );
    const state = replaced(start, 1, 'fixed.in', '1.in');
    expect(runsOf(state)).toEqual({ small: [1, 2], large: [3] });

    const undone = after(state, {
      type: 'fileUndone',
      spot: { kind: 'run', input: 'input', row: 0 },
    });
    expect(undone.values.scoreGroups).toEqual(start.values.scoreGroups);
  });

  it('keep the other run too that names the file replaced', () => {
    const state = replaced(
      withGroups(
        '[{input: 1.in, seed: 1}, {input: 1.in, seed: 2}, {input: 2.in, seed: 1}]',
        '{small: {input: 1.in}}',
      ),
      1,
      'fixed.in',
      '1.in',
    );
    expect(runsOf(state)).toEqual({ small: [1, 2] });
  });

  it('keep their runs while a value is typed through another run’s', () => {
    const start = withGroups(
      '[{size: 1}, {size: 2}]',
      '{one: {size: 1}, two: {size: 2}}',
    );
    const state = typed(start, 2, 'size', '', '1', '12');
    expect(runsOf(state)).toEqual({ one: [1], two: [2] });
    expect(typed(state, 2, 'size', '1', '', '2').values.scoreGroups).toEqual(
      start.values.scoreGroups,
    );
  });

  it('tell runs that come to share a value apart by another input', () => {
    const state = typed(
      withGroups('[{size: 1, seed: 7}, {size: 2, seed: 8}]', '{one: {size: 1}}'),
      2,
      'size',
      '1',
    );
    expect(runsOf(state)).toEqual({ one: [1] });
  });

  it('keep their runs while the files of several are taken out, then given again', () => {
    const start = withGroups(
      FILES,
      '{small: {input: 1.in}, large: {input: [2.in, 3.in]}}',
    );
    const empty = typed(typed(start, 1, 'input', ''), 2, 'input', '');
    const state = replaced(replaced(empty, 1, 'a.in', ''), 2, 'b.in', '');
    expect(runsOf(state)).toEqual({ small: [1], large: [2, 3] });
  });

  it('keep their runs once a run before them is removed while two are alike', () => {
    const alike = typed(
      withGroups('[{size: 1}, {size: 2}, {size: 3}]', '{two: {size: 2}}'),
      2,
      'size',
      '3',
    );
    const { runs } = alike.values;
    const state = after(alike, edited({ runs: { ...runs, rows: runs.rows.slice(1) } }));
    expect(runsOf(typed(state, 1, 'size', '4'))).toEqual({ two: [1] });
  });

  it('take in no run that is added, nor one a group names that no run had', () => {
    const start = withGroups(
      '[{size: 1}, {size: 2}]',
      '{one: {size: 1}, nine: {size: 9}}',
    );
    const { runs } = start.values;
    const added = after(
      start,
      edited({ runs: { ...runs, rows: [...runs.rows, { cells: { size: '' } }] } }),
    );
    expect(added.values.scoreGroups).toEqual(start.values.scoreGroups);
    expect(runsOf(typed(added, 3, 'size', '9')).one).toEqual([1]);
  });
});

describe('another workflow chosen', () => {
  const OTHER = 'my-org/tunable@v2';
  const chooseOther = (asks: DeclaredInput[]): TaskEditorEvent[] => [
    edited({ workflow: OTHER }),
    { type: 'workflowChosen', workflow: OTHER, declared: asks },
  ];

  it('lays the inputs out as it declares them, and back at the saved one as they were', () => {
    const state = after(
      opened(onServer()),
      ...chooseOther([declared('time_limit', 'text'), declared('seed', 'number')]),
    );
    expect(state.values.inputs.map(({ id, type }) => [id, type])).toEqual([
      ['time_limit', 'text'],
      ['seed', 'number'],
    ]);
    const back = after(state, edited({ workflow: 'unicon/checked@v1' }), {
      type: 'workflowChosen',
      workflow: 'unicon/checked@v1',
      declared: INPUTS,
    });
    expect(back.values.inputs).toEqual(back.base.values.inputs);
  });

  it('keeps a file waiting only while it takes that input as the same kind', () => {
    const state = after(opened(onServer()), ...choose(chosen('b.py')));
    const kept = after(state, ...chooseOther([declared('checker', 'file')]));
    expect(kept.files).toHaveLength(1);
    expect(valueOf(kept, 'checker')).toBe('checker/b.py');
    const dropped = after(state, ...chooseOther([declared('checker', 'folder')]));
    expect(dropped.files).toEqual([]);
    expect(valueOf(dropped, 'checker')).toBe('checker/checker.cpp');
  });

  it('keeps what is typed for the inputs it has too, and who gives each', () => {
    const start = opened(onServer(SUM.replace('}', ', seed: 1}')));
    const typed = after(
      start,
      edited({
        inputs: start.values.inputs.map((input) =>
          input.id === 'time_limit' ? { ...input, value: '7' } : input,
        ),
      }),
    );
    const given = after(typed, edited(givenBy(typed.values, 'seed', 'per-run')));

    const state = after(
      given,
      ...chooseOther([declared('time_limit', 'number'), declared('seed', 'number')]),
    );

    expect(valueOf(state, 'time_limit')).toBe('7');
    expect(state.values.inputs.find(({ id }) => id === 'seed')?.give).toBe('per-run');
    expect(state.values.runs.inputs).toEqual(['seed']);
  });

  it('gives an input the last one had not as the task has it saved, a column for each run', () => {
    const settings = `${SUM}runs: [{seed: 1}, {seed: 2}]\n`;
    const asks = [...INPUTS, declared('seed', 'number')];
    const start = opened(onServer(settings, 'read', form(undefined, asks)));
    const without = after(start, ...chooseOther(INPUTS));
    expect(without.values.runs.inputs).toEqual([]);

    const THIRD = 'my-org/seeded@v1';
    const state = after(without, edited({ workflow: THIRD }), {
      type: 'workflowChosen',
      workflow: THIRD,
      declared: asks,
    });
    expect(state.values.inputs.find(({ id }) => id === 'seed')?.give).toBe('per-run');
    expect(state.values.runs.inputs).toEqual(['seed']);
  });

  it('gives the groups and checks back what they had of its inputs once the saved one is chosen again, and keeps one added', () => {
    const settings = `name: Sum
workflow: unicon/checked@v1
inputs: {language: {contestant: {parts: [{}, {}]}}}
runs: [{language: 1}, {language: 2}]
scoring: {groups: {small: {language: 1}}, values: {}}
checks: [{submit: {language: [a, b]}, expect: {}}]
`;
    const asks = [declared('language', 'text')];
    const start = opened(onServer(settings, 'read', form(undefined, asks)));
    const added = { key: 'new', name: 'mine', picks: {}, none: true };
    const left = after(start, ...chooseOther([declared('size', 'number')]));
    const other = after(
      left,
      edited({ scoreGroups: [...left.values.scoreGroups, added] }),
    );

    const back = after(other, edited({ workflow: 'unicon/checked@v1' }), {
      type: 'workflowChosen',
      workflow: 'unicon/checked@v1',
      declared: asks,
    });

    expect(back.values.scoreGroups).toEqual([...start.values.scoreGroups, added]);
    expect(back.values.checks).toEqual(start.values.checks);
    expect(back.values.runs).toEqual(start.values.runs);
  });

  it('takes what a check submits for an input it has not', () => {
    const settings = `name: Sum
workflow: unicon/checked@v1
inputs: {language: {contestant: {}}, size: {contestant: {}}}
checks: [{submit: {language: python, size: 1}, expect: {}}]
`;
    const asks = [declared('language', 'text'), declared('size', 'number')];
    const state = after(
      opened(onServer(settings, 'read', form(undefined, asks))),
      ...chooseOther([declared('size', 'number')]),
    );
    expect(state.values.checks[0]?.submit).toEqual({ size: '1' });
  });

  it('takes the runs’ columns it has no input for, with the groups picking by them', () => {
    const settings = `${SUM}runs: [{seed: 1, size: 2}]
scoring: {groups: {small: {seed: 1}}, values: {}}
`;
    const state = after(
      opened(onServer(settings)),
      ...chooseOther([declared('size', 'number')]),
    );
    expect(state.values.runs).toEqual({
      inputs: ['size'],
      rows: [{ cells: { size: '2' } }],
    });
    expect(state.values.scoreGroups[0]?.picks).toEqual({});
  });
});

describe('a contestant’s input made a setting', () => {
  it('leaves nothing of it in what the checks submit', () => {
    const settings = `name: Sum
workflow: unicon/checked@v1
inputs: {language: {contestant: {}}}
checks: [{submit: {language: python}, expect: {}}]
`;
    const { values } = opened(onServer(settings));
    expect(values.checks[0]?.submit).toEqual({ language: 'python' });
    expect(givenBy(values, 'language', 'setting').checks[0]?.submit).toEqual({});
  });
});

describe('a formula checked', () => {
  it('gives the line its tree only while it still says what was checked', () => {
    const settings = `${SUM}scoring: {values: {total: 1}}\n`;
    const start = opened(onServer(settings));
    const [value] = start.values.scoreValues;
    if (value === undefined) throw new Error('no value');
    const answered = (text: string): TaskEditorEvent => ({
      type: 'formulasChecked',
      answers: new Map([[value.key, { ...checked(text), text, at: 'here' }]]),
    });
    const line = edited({ scoreValues: [{ ...value, text: '2' }] });
    expect(after(start, line, answered('2')).values.scoreValues[0]).toMatchObject({
      tree: '2',
      built: '2',
    });
    expect(after(start, line, answered('3')).values.scoreValues[0]?.tree).toBe('1');
  });
});
