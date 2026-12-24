import { describe, expect, it } from 'vitest';
import type { Values } from '../../shared/values';
import { CLASSIC, valuesOf } from '@/test/workflows';
import { nth } from '@/test/nth';
import {
  addLink,
  addStep,
  clearPort,
  entryFields,
  fileToInput,
  idOfPath,
  inputToFile,
  moveFile,
  removeEntry,
  removeInput,
  removeStep,
  renameInput,
  renameStep,
  setDescription,
  setEnvironment,
  setEntry,
  setInput,
  setLink,
  setValue,
  unwire,
  wire,
} from './edit';
import { readWorkflow, refText } from '../model';

const BASE: Values = {
  inputs: {
    submission: { type: 'file', title: 'Solution' },
    time_limit: 'number',
    input: 'file',
    answer: 'file',
  },
  steps: [
    {
      id: 'run',
      use: 'unicon/exec',
      with: {
        program: ['${{ inputs.submission }}'],
        language: 'c',
        manifest: '${{ inputs.input }}',
        entry: '--limit ${{ inputs.time_limit }}',
        cpu_time_limit: '${{ inputs.time_limit }}',
        memory_limit: 256,
      },
    },
    {
      id: 'check',
      use: 'unicon/exec',
      with: {
        program: ['${{ workflow.diff/ }}'],
        language: 'python',
        manifest: '${{ steps.run.output }}',
        data: { answer: '${{ inputs.answer }}' },
      },
    },
  ],
  outputs: { log: '${{ steps.run.log }}' },
};

const ids = (values: Values) => readWorkflow(values).steps.map((step) => step.id);
/** The `with` of the step at `index`. */
const given = (values: Values, index: number) =>
  ((values.steps as Values[])[index]?.with ?? {}) as Values;

describe('editing the draft’s values', () => {
  it('changes a copy, leaving the values it was given as they were', () => {
    const before = structuredClone(BASE);
    setValue(BASE, 0, 'memory_limit', 512);
    removeStep(BASE, 0);
    renameInput(BASE, 'time_limit', 'limit');

    expect(BASE).toEqual(before);
  });

  it('gives a port a number, a boolean or text', () => {
    let values = setValue(BASE, 0, 'memory_limit', 512);
    values = setValue(values, 0, 'stops_others', true);
    values = setValue(values, 0, 'entry', '2026-10-09');

    expect(given(values, 0)).toMatchObject({
      memory_limit: 512,
      stops_others: true,
      entry: '2026-10-09',
    });
    expect(readWorkflow(values).steps[0]?.with.memory_limit).toEqual({
      kind: 'literal',
      value: 512,
    });
  });

  it('keeps a step with no id at its own place', () => {
    const values: Values = {
      inputs: { a: 'file' },
      steps: [{ use: 'unicon/exec' }, { id: 'b', use: 'unicon/exec' }],
    };

    expect(ids(values)).toEqual(['', 'b']);
    expect(ids(renameStep(values, 1, 'c'))).toEqual(['', 'c']);
  });

  it('keeps a title when the unit is set', () => {
    const from = { kind: 'steps' as const, name: 'run', output: 'time_ms' };
    const titled = setEntry(BASE, 'time', { from, title: 'Run time' });
    const withUnit = setEntry(titled, 'time', { from, title: 'Run time', unit: 'ms' });

    expect((withUnit.outputs as Values).time).toEqual({
      from: '${{ steps.run.time_ms }}',
      title: 'Run time',
      unit: 'ms',
    });
  });

  it('adds a step named for its primitive, at the end, with nothing given yet', () => {
    const once = addStep(BASE, 'unicon/exec', 'exec');
    const again = addStep(once, 'unicon/exec', 'exec');

    expect(ids(again)).toEqual(['run', 'check', 'exec', 'exec-2']);
    expect((again.steps as Values[])[3]).toEqual({
      id: 'exec-2',
      use: 'unicon/exec',
      with: {},
    });
  });

  it('adds the first step to a draft with no steps', () => {
    expect(addStep({}, 'unicon/exec', 'exec')).toEqual({
      steps: [{ id: 'exec', use: 'unicon/exec', with: {} }],
    });
  });

  it('wires a port and gives one a value or nothing', () => {
    const wired = wire(BASE, 0, 'entry', { kind: 'inputs', name: 'submission' }, false);
    const valued = setValue(BASE, 0, 'language', 'cpp');
    const cleared = clearPort(BASE, 0, 'entry');

    expect(given(wired, 0).entry).toBe('${{ inputs.submission }}');
    expect(given(valued, 0).language).toBe('cpp');
    expect(given(cleared, 0)).not.toHaveProperty('entry');
  });

  it('wires a port that takes many as a list even of one, never the same one twice', () => {
    const submission = { kind: 'inputs' as const, name: 'submission' };
    const answer = { kind: 'inputs' as const, name: 'answer' };
    const once = wire(BASE, 0, 'program', submission, true);
    const twice = wire(once, 0, 'program', answer, true);

    expect(given(once, 0).program).toEqual(['${{ inputs.submission }}']);
    expect(given(wire(BASE, 0, 'program', answer, true), 1).program).toEqual([
      '${{ workflow.diff/ }}',
    ]);
    expect(given(twice, 0).program).toEqual([
      '${{ inputs.submission }}',
      '${{ inputs.answer }}',
    ]);
    expect(wire(twice, 0, 'program', submission, true)).toEqual(twice);
    expect(readWorkflow(twice).steps[0]?.with.program).toEqual({
      kind: 'list',
      items: [
        { kind: 'wire', ref: submission },
        { kind: 'wire', ref: answer },
      ],
    });
  });

  it('replaces the wire of a port that takes one', () => {
    const wired = wire(BASE, 0, 'manifest', { kind: 'inputs', name: 'answer' }, false);

    expect(given(wired, 0).manifest).toBe('${{ inputs.answer }}');
  });

  it('removes one wire of a list, leaving the rest as a list, and the port with the last', () => {
    const submission = { kind: 'inputs' as const, name: 'submission' };
    const answer = { kind: 'inputs' as const, name: 'answer' };
    const two = wire(BASE, 0, 'program', answer, true);
    const one = unwire(two, 0, 'program', submission);

    expect(given(one, 0).program).toEqual(['${{ inputs.answer }}']);
    expect(given(unwire(one, 0, 'program', answer), 0)).not.toHaveProperty('program');
    expect(given(removeInput(two, 'answer'), 0).program).toEqual([
      '${{ inputs.submission }}',
    ]);
  });

  it('gives a step with no with a mapping for its first port', () => {
    const added = addStep(
      { steps: [{ id: 'a', use: 'unicon/exec' }] },
      'unicon/exec',
      'exec',
    );
    const wired = wire(added, 0, 'manifest', { kind: 'inputs', name: 'input' }, false);

    expect(given(wired, 0)).toEqual({ manifest: '${{ inputs.input }}' });
  });

  it('moves the steps when a step comes to read a later one', () => {
    const added = addStep(BASE, 'unicon/exec', 'exec');
    const moved = wire(
      added,
      0,
      'entry',
      {
        kind: 'steps',
        name: 'exec',
        output: 'log',
      },
      false,
    );

    expect(ids(moved)).toEqual(['exec', 'run', 'check']);
    expect(given(moved, 1).entry).toBe('${{ steps.exec.log }}');
  });

  it('removes a step with every wire from it and every output reading it', () => {
    const removed = removeStep(BASE, 0);

    expect(ids(removed)).toEqual(['check']);
    expect(given(removed, 0)).toEqual({
      program: ['${{ workflow.diff/ }}'],
      language: 'python',
      data: { answer: '${{ inputs.answer }}' },
    });
    expect(removed.outputs).toEqual({});
  });

  it('removes a step’s wires inside a mapping or a list, leaving the others there', () => {
    const wired: Values = {
      steps: [
        { id: 'run', use: 'unicon/exec', with: {} },
        {
          id: 'check',
          use: 'unicon/exec',
          with: {
            data: {
              output: '${{ steps.run.output }}',
              answer: '${{ inputs.answer }}',
              logs: ['${{ steps.run.log }}', '${{ inputs.log }}'],
            },
            only: { output: '${{ steps.run.output }}' },
          },
        },
      ],
    };
    expect(given(removeStep(wired, 0), 0)).toEqual({
      data: { answer: '${{ inputs.answer }}', logs: ['${{ inputs.log }}'] },
    });
  });

  it('renames a step and an input, every reference following, the input in its place', () => {
    const step = renameStep(BASE, 0, 'solution');
    const input = renameInput(BASE, 'time_limit', 'limit');

    expect(given(step, 1).manifest).toBe('${{ steps.solution.output }}');
    expect(step.outputs).toEqual({ log: '${{ steps.solution.log }}' });
    expect(Object.keys(input.inputs as Values)).toEqual([
      'submission',
      'limit',
      'input',
      'answer',
    ]);
    expect(given(input, 0)).toMatchObject({
      entry: '--limit ${{ inputs.limit }}',
      cpu_time_limit: '${{ inputs.limit }}',
    });
  });

  it('declares inputs in the short form when only the type is given', () => {
    let values = setInput(BASE, 'language', { type: 'enum', options: ['c', 'cpp'] });
    values = setInput(values, 'key', { type: 'text', optional: true });
    values = setInput(values, 'episodes', { type: 'number', optional: false });

    expect(values.inputs).toMatchObject({
      language: { type: 'enum', options: ['c', 'cpp'] },
      key: { type: 'text', optional: true },
      episodes: 'number',
    });
  });

  it('names an input for the task’s form, and leaves out what is empty', () => {
    const helped = setInput(BASE, 'time_limit', {
      type: 'number',
      title: 'Time limit',
      unit: 's',
      help: 'The time the program may use.',
    });
    expect((helped.inputs as Values).time_limit).toEqual({
      type: 'number',
      title: 'Time limit',
      unit: 's',
      help: 'The time the program may use.',
    });
    const plain = setInput(helped, 'time_limit', {
      type: 'number',
      title: '',
      unit: null,
      help: 'The time the program may use.',
    });
    expect((plain.inputs as Values).time_limit).toEqual({
      type: 'number',
      help: 'The time the program may use.',
    });
  });

  it('removes an input with every port reading it', () => {
    const removed = removeInput(BASE, 'time_limit');

    expect(given(removed, 0)).not.toHaveProperty('entry');
    expect(given(removed, 0)).not.toHaveProperty('cpu_time_limit');
    expect(readWorkflow(removed).inputs.map((each) => each.id)).toEqual([
      'submission',
      'input',
      'answer',
    ]);
  });

  it('writes what the workflow does first, and removes it when nothing is said', () => {
    const said = setDescription(BASE, '  Runs it once.  ');
    const twice = setDescription(said, 'Compiles it.\nThen runs it once.');

    expect(Object.keys(said)[0]).toBe('description');
    expect(said.description).toBe('Runs it once.');
    expect(twice.description).toBe('Compiles it.\nThen runs it once.');
    expect(setDescription(twice, '   ')).not.toHaveProperty('description');
  });

  it("writes the workflow's own packages after its description, and removes them with none", () => {
    const said = setDescription(BASE, 'Runs it once.');
    const given = setEnvironment(said, { python: { packages: ['six'] } });
    const changed = setEnvironment(given, { r: { version: '4.4' } });

    expect(Object.keys(given).slice(0, 3)).toEqual([
      'description',
      'environment',
      'inputs',
    ]);
    expect(changed.environment).toEqual({ r: { version: '4.4' } });
    expect(setEnvironment(changed, undefined)).not.toHaveProperty('environment');
  });

  it('writes an output short, or with what its number means', () => {
    const from = { kind: 'steps' as const, name: 'run', output: 'time_ms' };
    const short = setEntry(BASE, 'time', { from });
    const meant = setEntry(BASE, 'time', { from, title: 'Run time', unit: 'ms' });

    expect((short.outputs as Values).time).toBe('${{ steps.run.time_ms }}');
    expect((meant.outputs as Values).time).toEqual({
      from: '${{ steps.run.time_ms }}',
      title: 'Run time',
      unit: 'ms',
    });
    expect(removeEntry(meant, 'time').outputs).toEqual({ log: '${{ steps.run.log }}' });
  });

  it('writes an output with a title as a mapping, and short again once it has none', () => {
    const log = nth(readWorkflow(BASE).outputs, 0);
    const from = { kind: 'steps' as const, name: 'run', output: 'log' };
    const titled = setEntry(
      BASE,
      'log',
      entryFields(log, 'text', { from, title: 'Compile log', unit: 'lines' }),
    );

    expect((titled.outputs as Values).log).toEqual({
      from: refText(from),
      title: 'Compile log',
    });
    const titledLog = nth(readWorkflow(titled).outputs, 0);
    expect(titledLog).toMatchObject({ title: 'Compile log', unit: null, short: false });
    const plain = setEntry(
      titled,
      'log',
      entryFields(titledLog, 'text', { from, title: null }),
    );
    expect((plain.outputs as Values).log).toBe(refText(from));
  });

  it('keeps an output’s unit while it reads a number, or what it reads is not known', () => {
    const entry = {
      ...nth(readWorkflow(BASE).outputs, 0),
      title: 'Run time',
      unit: 'ms',
    };
    const time = { kind: 'steps' as const, name: 'run', output: 'time_ms' };

    expect(entryFields(entry, 'number', { from: time })).toMatchObject({
      title: 'Run time',
      unit: 'ms',
    });
    expect(entryFields(entry, null, { from: time }).unit).toBe('ms');
    expect(entryFields(entry, 'text', { from: time })).toMatchObject({
      title: 'Run time',
      unit: null,
    });
  });

  it('builds classic from an empty draft, its parts in the format’s order', () => {
    let values: Values = {};
    values = setEntry(values, 'time_ms', {
      from: { kind: 'steps', name: 'exec', output: 'time_ms' },
    });
    values = addStep(values, 'unicon/exec', 'exec');
    values = addStep(values, 'unicon/exec', 'exec');
    values = setInput(values, 'submission', { type: 'file' });
    values = setInput(values, 'input', { type: 'file' });
    values = wire(values, 0, 'program', { kind: 'inputs', name: 'submission' }, true);
    values = wire(values, 0, 'manifest', { kind: 'inputs', name: 'input' }, false);
    values = wire(
      values,
      1,
      'manifest',
      {
        kind: 'steps',
        name: 'exec',
        output: 'output',
      },
      false,
    );

    expect(Object.keys(values)).toEqual(['inputs', 'steps', 'outputs']);
    expect(ids(values)).toEqual(['exec', 'exec-2']);
    expect(readWorkflow(values).inputs.map((input) => input.id)).toEqual(
      readWorkflow(valuesOf(CLASSIC))
        .inputs.map((input) => input.id)
        .filter((id) => id === 'submission' || id === 'input'),
    );
  });

  it('reads a named set of files and a step output with a dotted name', () => {
    const values: Values = {
      steps: [
        {
          id: 'compare',
          use: 'unicon/exec',
          with: {
            program: ['${{ workflow.diff/ }}'],
            manifest: '${{ workflow.diff/program.yaml }}',
            data: {
              output: '${{ steps.solution.output }}',
              answer: '${{ inputs.answer }}',
            },
          },
        },
      ],
      outputs: {
        time_ms: {
          from: '${{ steps.game.contestant.time_ms }}',
          title: 'Run time',
          unit: 'ms',
        },
      },
    };
    const workflow = readWorkflow(values);
    expect(workflow.steps[0]?.with.data?.kind).toBe('mapping');
    expect(workflow.steps[0]?.with.manifest).toMatchObject({
      kind: 'wire',
      ref: { kind: 'workflow', name: 'diff/program.yaml' },
    });
    expect(workflow.outputs[0]).toMatchObject({
      name: 'time_ms',
      title: 'Run time',
      unit: 'ms',
      from: { kind: 'steps', name: 'game', output: 'contestant.time_ms' },
    });
  });

  it('writes a workflow-owned folder wire', () => {
    const values = wire(
      BASE,
      0,
      'program',
      { kind: 'workflow', name: 'checker/' },
      false,
    );

    expect(readWorkflow(values).steps[0]?.with.program).toEqual({
      kind: 'wire',
      ref: { kind: 'workflow', name: 'checker/' },
    });
  });
});

describe('links between steps', () => {
  const steps: Values = {
    steps: ['contestant', 'judge', 'decide'].map((id) => ({
      id,
      use: 'unicon/exec',
      with: {},
    })),
    outputs: {},
  };

  it('writes a link after the steps, and one the other way makes it both ways', () => {
    const one = addLink(steps, 'contestant', 'judge');
    expect(Object.keys(one)).toEqual(['steps', 'links', 'outputs']);
    expect(one.links).toEqual(['contestant -> judge']);
    expect(addLink(one, 'judge', 'contestant').links).toEqual(['contestant <-> judge']);
    expect(addLink(one, 'contestant', 'judge').links).toEqual(['contestant -> judge']);
  });

  it('turns a link round, makes it both ways, or removes it, and the last removes links', () => {
    const one = { ...steps, links: ['contestant -> judge', 'odd'] };
    expect(
      setLink(one, 0, { from: 'judge', to: 'contestant', both: false }).links,
    ).toEqual(['judge -> contestant', 'odd']);
    expect(
      setLink(one, 0, { from: 'contestant', to: 'judge', both: true }).links,
    ).toEqual(['contestant <-> judge', 'odd']);
    expect(setLink(one, 0, null).links).toEqual(['odd']);
    expect(
      setLink({ ...steps, links: ['contestant -> judge'] }, 0, null),
    ).not.toHaveProperty('links');
  });

  it('renames a step in its links, and removing a step removes its links', () => {
    const linked = { ...steps, links: ['contestant <-> judge', 'judge -> decide'] };
    expect(renameStep(linked, 1, 'referee').links).toEqual([
      'contestant <-> referee',
      'referee -> decide',
    ]);
    expect(removeStep(linked, 2).links).toEqual(['contestant <-> judge']);
    expect(
      readWorkflow(removeStep(linked, 2)).steps.map((step) => step.linked),
    ).toEqual([true, true]);
  });
});

describe('an input given by the workflow, and a file given by the task', () => {
  const READS: Values = {
    inputs: { answer: { type: 'file', title: 'Answer' }, input: 'file' },
    steps: [
      {
        id: 'check',
        use: 'unicon/exec',
        with: {
          manifest: '${{ inputs.input }}',
          data: { answer: '${{ inputs.answer }}' },
          entry: '--answer ${{ inputs.answer }}',
        },
      },
    ],
  };

  it('makes every reader of an input read the file instead, and drops the input', () => {
    const values = inputToFile(READS, 'answer', 'data/answer.txt');

    expect(values.inputs).toEqual({ input: 'file' });
    expect(given(values, 0)).toEqual({
      manifest: '${{ inputs.input }}',
      data: { answer: '${{ workflow.data/answer.txt }}' },
      entry: '--answer ${{ workflow.data/answer.txt }}',
    });
  });

  it('makes a file an input again, read wherever the file was', () => {
    const back = fileToInput(
      inputToFile(READS, 'answer', 'data/answer.txt'),
      'data/answer.txt',
      'answer',
      'file',
    );

    expect((back.inputs as Values).answer).toBe('file');
    expect(given(back, 0).data).toEqual({ answer: '${{ inputs.answer }}' });
    expect(JSON.stringify(back)).not.toContain('workflow.');
  });

  it('declares the first input of a workflow that had none, before its steps', () => {
    const values: Values = {
      steps: [
        {
          id: 'diff',
          use: 'unicon/exec',
          with: { program: ['${{ workflow.diff/ }}'] },
        },
      ],
    };
    const back = fileToInput(values, 'diff/', 'diff', 'folder');

    expect(Object.keys(back)).toEqual(['inputs', 'steps']);
    expect(readWorkflow(back).inputs).toMatchObject([{ id: 'diff', type: 'folder' }]);
    expect(given(back, 0).program).toEqual(['${{ inputs.diff }}']);
  });

  it('moves the readers of one file to another, and no other reference', () => {
    const values = setValue(
      inputToFile(READS, 'answer', 'a.txt'),
      0,
      'manifest',
      '${{ workflow.a.txt.bak }}',
    );
    const moved = moveFile(values, 'a.txt', 'b.txt');

    expect(given(moved, 0).data).toEqual({ answer: '${{ workflow.b.txt }}' });
    expect(given(moved, 0).manifest).toBe('${{ workflow.a.txt.bak }}');
  });

  it('names an input after a path’s last part, without its extension', () => {
    expect(idOfPath('diff/')).toBe('diff');
    expect(idOfPath('checker/program.yaml')).toBe('program');
    expect(idOfPath('Data Sets/answer-1.txt')).toBe('answer_1');
    expect(idOfPath('.hidden')).toBe('file');
    // The server takes a name only when it starts with a letter.
    expect(idOfPath('tests/01.in')).toBe('file_01');
    expect(idOfPath(`${'a'.repeat(39)}_b.txt`)).toBe('a'.repeat(39));
  });
});
