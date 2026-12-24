import { describe, expect, it } from 'vitest';
import { inputField, languageField } from '@/test/contestant';
import {
  checkDraft,
  emptyDraft,
  pathOf,
  submittedInputs,
  uploadsOf,
  type Draft,
} from './draft';

const MB = 1024 * 1024;

function file(name: string, size: number, type = ''): File {
  return new File([new Uint8Array(size)], name, { type });
}

/** A file as a folder picker gives it: with its path inside the folder chosen. */
function inFolder(path: string, size = 1): File {
  const found = file(path.slice(path.lastIndexOf('/') + 1), size);
  Object.defineProperty(found, 'webkitRelativePath', { value: path });
  return found;
}

const solution = inputField();
const program = inputField({
  id: 'program',
  type: 'folder',
  label: 'Your program',
  max_size: 20,
});
/** A number of 30 significant digits, past what a float holds. */
const THIRTY = '0.123456789012345678901234567891';
const alpha = inputField({
  id: 'alpha',
  type: 'number',
  label: 'Alpha',
  min: '0',
  max: '1',
});
const language = inputField({
  id: 'language',
  type: 'enum',
  label: 'Language',
  options: [
    { id: 'c', name: 'C' },
    { id: 'cpp', name: 'C++' },
  ],
});

describe('the panel inputs', () => {
  it('starts each input empty or at its default', () => {
    const draft = emptyDraft([
      solution,
      program,
      language,
      inputField({
        id: 'level',
        type: 'enum',
        options: [
          { id: 'a', name: 'a' },
          { id: 'b', name: 'b' },
        ],
        default: 'b',
      }),
      inputField({ id: 'alpha', type: 'number', default: '0.5' }),
      inputField({ id: 'fast', type: 'boolean', default: true }),
    ]);
    expect(draft).toEqual({
      submission: { kind: 'files', files: [] },
      program: { kind: 'files', files: [] },
      language: { kind: 'choice', option: '' },
      level: { kind: 'choice', option: 'b' },
      alpha: { kind: 'text', text: '0.5' },
      fast: { kind: 'flag', checked: true },
    });
    expect(emptyDraft([languageField])).toEqual({
      language: { kind: 'choice', option: 'python' },
    });
  });
});

describe('where each file goes under its input', () => {
  it('keeps a folder’s layout, the chosen folder’s own name left off', () => {
    expect(pathOf(program, inFolder('mine/src/Main.java'))).toBe('src/Main.java');
    expect(pathOf(program, file('Main.java', 1))).toBe('Main.java');
  });

  it('names the one file of a file input by its name', () => {
    expect(pathOf(solution, inFolder('mine/main.py'))).toBe('main.py');
  });
});

describe('the checks before anything is sent', () => {
  const inputs = [solution, program, alpha, language];
  const full: Draft = {
    submission: { kind: 'files', files: [file('main.py', 10)] },
    program: { kind: 'files', files: [inFolder('p/a.c', 5), inFolder('p/b/c.h', 5)] },
    alpha: { kind: 'text', text: '0.25' },
    language: { kind: 'choice', option: 'cpp' },
  };

  it('passes a draft that fits', () => {
    expect(checkDraft(inputs, full)).toBeNull();
  });

  it('names what is missing, taking an empty text as given', () => {
    expect(
      checkDraft([...inputs, inputField({ id: 'notes', type: 'text' })], {
        submission: { kind: 'files', files: [] },
        program: { kind: 'files', files: [] },
        alpha: { kind: 'text', text: ' ' },
        language: { kind: 'choice', option: '' },
        notes: { kind: 'text', text: '' },
      })?.extensions.errors,
    ).toEqual([
      { input: 'submission', message: 'This input needs a file.' },
      { input: 'program', message: 'This input needs at least one file.' },
      { input: 'alpha', message: 'Give a number in plain digits, such as 2.5.' },
      { input: 'language', message: 'Choose one of C, C++.' },
    ]);
  });

  it.each([
    ['0', null],
    ['1.0', null],
    [THIRTY, null],
    ['-0.1', 'This must be at least 0.'],
    ['1.5', 'This must be at most 1.'],
    ['.5', 'Give a number in plain digits, such as 2.5.'],
    ['1e0', 'Give a number in plain digits, such as 2.5.'],
  ])('holds the number %s to what the server takes', (text, message) => {
    expect(
      checkDraft([alpha], { alpha: { kind: 'text', text } })?.extensions.errors ?? null,
    ).toEqual(message === null ? null : [{ input: 'alpha', message }]);
  });

  it('holds an input’s files together to its size, naming the input', () => {
    const refused = checkDraft(inputs, {
      ...full,
      program: {
        kind: 'files',
        files: [inFolder('p/a.c', 15), inFolder('p/b.c', 6)],
      },
    });
    expect(refused?.code).toBe('too_large');
    expect(refused?.extensions).toEqual({ limit: 20, input: 'program' });
  });

  it('holds each part to its own size, and asks for one part at least', () => {
    const route = inputField({
      id: 'route',
      parts: [
        { title: 'Small grid', max_size: 10 * MB },
        { title: null, max_size: 50 * MB },
      ],
    });
    const small = file('a.txt', 1);
    expect(
      checkDraft([route], {
        route: {
          kind: 'parts',
          parts: [
            { kind: 'files', files: [small] },
            { kind: 'files', files: [] },
          ],
        },
      }),
    ).toBeNull();
    expect(checkDraft([route], emptyDraft([route]))?.extensions.errors).toEqual([
      { input: 'route', message: 'Give at least one part of this input.' },
    ]);
    expect(
      checkDraft([route], {
        route: {
          kind: 'parts',
          parts: [
            { kind: 'files', files: [small] },
            { kind: 'files', files: [file('b.txt', 50 * MB + 1)] },
          ],
        },
      })?.extensions,
    ).toEqual({ limit: 50 * MB, input: 'route', part: 2 });
  });

  it('holds one file to its input’s size', () => {
    const refused = checkDraft([inputField({ max_size: MB })], {
      submission: { kind: 'files', files: [file('big.py', MB + 1)] },
    });
    expect(refused?.extensions).toEqual({ limit: MB, input: 'submission' });
  });
});

describe('what a submit sends', () => {
  it('sends a number as the digits it was typed as', () => {
    const ratio = inputField({ id: 'ratio', type: 'number' });
    const sent = submittedInputs(
      [ratio],
      { ratio: { kind: 'text', text: ` ${THIRTY} ` } },
      () => '',
    );
    expect(sent).toEqual({ ratio: { uploads: [], value: THIRTY } });
  });

  it('names the uploads of each file input, or the value', () => {
    const main = file('main.py', 1);
    const header = inFolder('p/b/c.h');
    const sent = submittedInputs(
      [
        solution,
        program,
        alpha,
        languageField,
        inputField({ id: 'fast', type: 'boolean' }),
        inputField({ id: 'notes', type: 'text' }),
      ],
      {
        submission: { kind: 'files', files: [main] },
        program: { kind: 'files', files: [header] },
        alpha: { kind: 'text', text: ' 0.5 ' },
        language: { kind: 'choice', option: 'python' },
        fast: { kind: 'flag', checked: false },
        notes: { kind: 'text', text: 'hello' },
      },
      (input, chosen) => `${input}:${chosen === main ? 'u-main' : 'u-header'}`,
    );
    expect(sent).toEqual({
      submission: { uploads: ['submission:u-main'] },
      program: { uploads: ['program:u-header'] },
      alpha: { uploads: [], value: '0.5' },
      language: { uploads: [], value: 'python' },
      fast: { uploads: [], value: false },
      notes: { uploads: [], value: 'hello' },
    });
  });

  it('sends a per-row input as one part from 1, leaving out a part not given', () => {
    const route = inputField({
      id: 'route',
      parts: [
        { title: 'Small grid', max_size: MB },
        { title: 'Big grid', max_size: MB },
      ],
    });
    const small = file('a.txt', 1);
    expect(
      submittedInputs(
        [route],
        {
          route: {
            kind: 'parts',
            parts: [
              { kind: 'files', files: [small] },
              { kind: 'files', files: [] },
            ],
          },
        },
        () => 'up',
      ),
    ).toEqual({
      route: { uploads: [], parts: { '1': { uploads: ['up'] } } },
    });
  });

  it('gives each part of a number input its own value', () => {
    const seed = inputField({
      id: 'seed',
      type: 'number',
      min: '0',
      max: '9',
      parts: [
        { title: 'Small grid', max_size: MB },
        { title: null, max_size: MB },
      ],
    });
    const draft = emptyDraft([seed]);
    expect(draft).toEqual({
      seed: {
        kind: 'parts',
        parts: [
          { kind: 'text', text: '' },
          { kind: 'text', text: '' },
        ],
      },
    });
    const fixed: Draft = {
      seed: {
        kind: 'parts',
        parts: [
          { kind: 'text', text: ' 4 ' },
          { kind: 'text', text: '' },
        ],
      },
    };
    expect(checkDraft([seed], fixed)).toBeNull();
    expect(submittedInputs([seed], fixed, () => '')).toEqual({
      seed: { uploads: [], parts: { '1': { uploads: [], value: '4' } } },
    });
  });

  it('sends every file of a folder part, each at its path in the folder', () => {
    const tree = inputField({
      id: 'tree',
      type: 'folder',
      parts: [{ title: null, max_size: MB }],
    });
    const files = [inFolder('p/a.c'), inFolder('p/lib/b.h')];
    const draft: Draft = { tree: { kind: 'parts', parts: [{ kind: 'files', files }] } };
    const found = uploadsOf([tree], draft);
    expect(found.map((each) => [pathOf(each.input, each.file), each.part])).toEqual([
      ['a.c', 1],
      ['lib/b.h', 1],
    ]);
    expect(submittedInputs([tree], draft, (_, chosen) => chosen.name)).toEqual({
      tree: { uploads: [], parts: { '1': { uploads: ['a.c', 'b.h'] } } },
    });
  });

  it('counts a true-or-false part always, and a text, number, file or choice when it is given', () => {
    const parts = [
      { title: 'Small grid', max_size: MB },
      { title: 'Big grid', max_size: MB },
    ];
    const sent = submittedInputs(
      [
        inputField({ id: 'flag', type: 'boolean', parts }),
        inputField({ id: 'note', type: 'text', parts }),
        inputField({ id: 'seed', type: 'number', parts }),
        inputField({ id: 'file', type: 'file', parts }),
        inputField({
          id: 'choice',
          type: 'enum',
          options: [{ id: 'python', name: 'Python' }],
          parts,
        }),
      ],
      {
        flag: {
          kind: 'parts',
          parts: [
            { kind: 'flag', checked: false },
            { kind: 'flag', checked: true },
          ],
        },
        note: {
          kind: 'parts',
          parts: [
            { kind: 'text', text: ' ' },
            { kind: 'text', text: '' },
          ],
        },
        seed: {
          kind: 'parts',
          parts: [
            { kind: 'text', text: ' 1 ' },
            { kind: 'text', text: '  ' },
          ],
        },
        file: {
          kind: 'parts',
          parts: [
            { kind: 'files', files: [file('a.txt', 1)] },
            { kind: 'files', files: [] },
          ],
        },
        choice: {
          kind: 'parts',
          parts: [
            { kind: 'choice', option: 'python' },
            { kind: 'choice', option: '' },
          ],
        },
      },
      () => 'up',
    );
    expect(sent).toEqual({
      flag: {
        uploads: [],
        parts: {
          '1': { uploads: [], value: false },
          '2': { uploads: [], value: true },
        },
      },
      note: { uploads: [], parts: { '1': { uploads: [], value: ' ' } } },
      seed: { uploads: [], parts: { '1': { uploads: [], value: '1' } } },
      file: { uploads: [], parts: { '1': { uploads: ['up'] } } },
      choice: { uploads: [], parts: { '1': { uploads: [], value: 'python' } } },
    });
  });
});
