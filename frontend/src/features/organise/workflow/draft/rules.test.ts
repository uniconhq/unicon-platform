import { describe, expect, it } from 'vitest';
import { parse } from 'yaml';
import { acceptsOf, CLASSIC, PRIMITIVES } from '@/test/workflows';
import { readWorkflow, type Ref } from '../model';
import { outputSources, outputType, type Catalogue } from '../catalogue';
import { byRef } from '../primitives';
import { dragRefusal, orderAfterWire, portFor } from './rules';

const catalogue: Catalogue = { primitives: byRef(PRIMITIVES), boxes: new Map() };

/** What exec's one form needs, so a step given it is a program compiled and run. */
const RUNS =
  'program: ["${{ inputs.submission }}"], language: c, data: {input: "${{ inputs.input }}"}, cpu_time_limit: 1, memory_limit: 256';

const WORKFLOW = readWorkflow(
  parse(`
inputs:
  submission: file
  language: {type: enum, options: [c, cpp]}
  wide: {type: enum, options: [c, cobol]}
  input: file
  limit: number
  episodes: number
  key: {type: text, optional: true}
  maybe: {type: folder, optional: true}
  flag: boolean
steps:
  - {id: build, use: unicon/exec, with: {program: ["\${{ inputs.submission }}"], language: c}}
  - {id: run, use: unicon/exec, with: {${RUNS}, entry: "\${{ steps.build.log }}"}}
  - {id: check, use: unicon/exec, with: {${RUNS}}}
  - {id: late, use: unicon/exec, with: {program: ["\${{ inputs.submission }}"], language: c}}
`),
);

const input = (name: string): Ref => ({ kind: 'inputs', name });
const output = (name: string, out: string): Ref => ({
  kind: 'steps',
  name,
  output: out,
});

describe('the drag rules', () => {
  it.each([
    ['a file into a folder port', 0, 'program', input('submission')],
    [
      'an enum into an enum port, its options checked after the drop',
      0,
      'language',
      input('wide'),
    ],
    ['a number into a text port', 1, 'entry', input('limit')],
    ['a boolean into a text port', 1, 'entry', input('flag')],
    ['a file input into a file port', 1, 'manifest', input('input')],
    [
      'an optional input into a required port, checked after the drop',
      0,
      'program',
      input('maybe'),
    ],
    [
      'a step output into a port that raises a limit, checked after the drop',
      1,
      'cpu_time_limit',
      output('check', 'time_ms'),
    ],
    [
      'a workflow file into a folder port',
      0,
      'program',
      { kind: 'workflow', name: 'checker/program.yaml' },
    ],
  ] as const)('lets %s be dropped', (_, step, port, source) => {
    expect(dragRefusal(WORKFLOW, catalogue, step, port, source)).toBeNull();
  });

  it.each([
    [
      'a number into a folder port',
      0,
      'program',
      input('limit'),
      'This takes a file or a folder, not a number.',
    ],
    [
      'a boolean into a file port',
      1,
      'manifest',
      input('flag'),
      'This takes a file, not true or false.',
    ],
    [
      'a number output into a file port',
      1,
      'manifest',
      output('check', 'time_ms'),
      'This takes a file, not a number.',
    ],
    [
      'a number into an enum port',
      2,
      'language',
      output('run', 'time_ms'),
      'This takes one of a list, not a number.',
    ],
    [
      'a folder into a file port',
      1,
      'manifest',
      { kind: 'workflow', name: 'checker/' },
      'This takes a file, not a folder.',
    ],
    [
      'an outcome',
      3,
      'entry',
      output('check', 'ended'),
      'This takes text, a number, true or false or one of a list, not an outcome.',
    ],
    [
      'a step reading its own output',
      1,
      'memory_limit',
      output('run', 'time_ms'),
      'A step can’t read its own output.',
    ],
    [
      'a loop',
      0,
      'entry',
      output('run', 'log'),
      'That would make a loop: run already reads this step.',
    ],
  ] as const)('greys out %s', (_, step, port, source, reason) => {
    expect(dragRefusal(WORKFLOW, catalogue, step, port, source)).toBe(reason);
  });

  it('lets a step read one listed after it when that makes no loop', () => {
    expect(
      dragRefusal(WORKFLOW, catalogue, 0, 'entry', output('late', 'log')),
    ).toBeNull();
  });

  it('moves the fewest steps when a step comes to read a later one', () => {
    const workflow = readWorkflow(
      parse(`
steps:
  - {id: a, use: unicon/exec}
  - {id: b, use: unicon/exec, with: {entry: "\${{ steps.a.log }}"}}
  - {id: c, use: unicon/exec, with: {entry: "\${{ steps.b.log }}"}}
  - {id: d, use: unicon/exec}
`),
    );

    expect(orderAfterWire(workflow, 0, 3)).toEqual([3, 0, 1, 2]);
    expect(orderAfterWire(workflow, 2, 3)).toEqual([0, 1, 3, 2]);
  });
});

describe('a wire dropped on a box', () => {
  it('goes to the input named as its source, given or not', () => {
    expect(portFor(WORKFLOW, catalogue, 1, input('language'))).toEqual({
      port: 'language',
    });
  });

  it('else goes to the first input given nothing, leaving the refusal to the drag rules', () => {
    expect(portFor(WORKFLOW, catalogue, 1, input('limit'))).toEqual({
      port: 'manifest',
    });
    expect(dragRefusal(WORKFLOW, catalogue, 1, 'manifest', input('limit'))).toBe(
      'This takes a file, not a number.',
    );
  });

  it('passes over a port of named files, which one wire cannot fill', () => {
    const given = readWorkflow(
      parse(`
inputs:
  submission: file
  input: file
steps:
  - {id: run, use: unicon/exec, with: {program: ["\${{ inputs.submission }}"], language: c, entry: main.c}}
`),
    );
    expect(portFor(given, catalogue, 0, input('input'))).toEqual({ port: 'manifest' });
    expect(dragRefusal(given, catalogue, 0, 'data', input('input'))).toBe(
      'This takes named files, which no wire gives.',
    );
  });

  it('picks from a run workflow’s inputs as its box declares them', () => {
    const boxed = readWorkflow(
      parse('steps:\n  - {id: build, use: kenny/inner@v1, with: {}}\n'),
    );
    const boxes = new Map([
      [
        'kenny/inner@v1',
        {
          newer: null,
          description: null,
          inputs: [
            {
              name: 'source',
              type: 'folder',
              optional: false,
              options: null,
              accepts: acceptsOf('folder'),
            },
          ],
          outputs: [],
        },
      ],
    ]);
    expect(portFor(boxed, { ...catalogue, boxes }, 0, input('submission'))).toEqual({
      port: 'source',
    });
  });

  it('says why when every input is given something, or the step is unknown', () => {
    const full = readWorkflow(
      parse(
        CLASSIC.replace(
          '        answer: ${{ inputs.answer }}\n',
          [
            '        answer: ${{ inputs.answer }}',
            '      entry: diff.py',
            '      manifest: ${{ workflow.diff/program.yaml }}',
            '      cpu_time_limit: 1',
            '      wall_time_limit: 2',
            '      memory_limit: 64',
            '',
          ].join('\n'),
        ),
      ),
    );
    expect(portFor(full, catalogue, 1, input('submission'))).toEqual({
      reason:
        'Every input of check is given something already. Open it to choose which to change.',
    });
    const unknown = readWorkflow(
      parse('steps:\n  - {id: x, use: kenny/nothing@v1, with: {}}\n'),
    );
    expect(portFor(unknown, catalogue, 0, input('submission'))).toEqual({
      reason:
        'kenny/nothing@v1 is not a primitive Unicon knows. Check its owner, name and version.',
    });
  });
});

describe('a run workflow as a step', () => {
  const boxed = readWorkflow(
    parse('steps:\n  - {id: build, use: kenny/inner@v1, with: {level: high}}\n'),
  );
  const boxes = new Map([
    [
      'kenny/inner@v1',
      {
        newer: null,
        description: null,
        inputs: [
          {
            name: 'level',
            type: 'enum',
            optional: false,
            options: ['low', 'high'],
            accepts: acceptsOf('enum'),
          },
        ],
        outputs: [
          { name: 'program', type: 'file', outcomes: null },
          { name: 'took_ms', type: 'number', outcomes: null },
        ],
      },
    ],
  ]);

  it('takes a wire its box says the port accepts', () => {
    const given = readWorkflow(
      parse(`
inputs:
  level: {type: enum, options: [low]}
  count: number
steps:
  - {id: build, use: kenny/inner@v1, with: {}}
`),
    );
    expect(
      dragRefusal(given, { ...catalogue, boxes }, 0, 'level', input('level')),
    ).toBeNull();
    expect(
      dragRefusal(given, { ...catalogue, boxes }, 0, 'level', input('count')),
    ).toBe('This takes one of a list, not a number.');
  });

  it('offers every output to be named, with its type', () => {
    expect(outputSources(boxed, { ...catalogue, boxes })).toEqual([
      { kind: 'steps', name: 'build', output: 'program' },
      { kind: 'steps', name: 'build', output: 'took_ms' },
    ]);
    expect(
      outputType(
        boxed,
        { ...catalogue, boxes },
        { kind: 'steps', name: 'build', output: 'took_ms' },
      ),
    ).toBe('number');
  });
});
