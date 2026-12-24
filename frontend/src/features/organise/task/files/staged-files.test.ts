import { describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { declared, requestOf } from '@/test/task-values';
import { problem, server } from '@/test/server';
import { TASK_API, fileContent, treeEntry } from '@/test/organiser';
import { readTask, type TaskValues } from '../task-values';
import { stageFiles, uploadFits, type StagedFile } from './staged-files';
import { namedElsewhere, type Spot } from './spots';

const PLACE = { kind: 'task', org: 'acme', contest: 'spring', task: 'sum' } as const;

/** A task whose `tests/` and `public/` hold files, each read with its token. */
function taskWithFiles() {
  const files: Record<string, string[]> = {
    tests: ['tests/main/1/input', 'tests/main/1/answer'],
    public: ['public/diagram.png'],
    'pack/mine': ['pack/mine/old.csv', 'pack/mine/kept.csv', 'pack/mine/new.csv'],
    pack: ['pack/a.csv', 'pack/mine/old.csv'],
    '': ['statement.md', 'common.ans'],
  };
  server.use(
    http.get(`${TASK_API}/tree`, ({ request }) => {
      const at = new URL(request.url).searchParams.get('path') ?? '';
      const under = files[at];
      return under === undefined
        ? problem(404, 'not_found')
        : HttpResponse.json(under.map((path) => treeEntry({ path, size: 1 })));
    }),
    http.get(`${TASK_API}/files/:path`, ({ params }) => {
      const path = decodeURIComponent(String(params['path']));
      return Object.values(files).flat().includes(path)
        ? HttpResponse.json(
            fileContent({ path, content: 'x', token: `token-${path}`, version: null }),
          )
        : problem(404, 'not_found');
    }),
  );
}

/** A file chosen inside a folder, as the browser's folder picker gives it. */
function inFolder(name: string, text: string): File {
  const file = new File([text], name);
  Object.defineProperty(file, 'webkitRelativePath', { value: `mine/${name}` });
  return file;
}

/** The task's cards as its settings give them, their checks' keys known. */
function cards(settings: string, files: StagedFile[] = []) {
  const values: TaskValues = readTask(requestOf(settings), []);
  return {
    values: {
      ...values,
      checks: values.checks.map((check, at) => ({
        ...check,
        key: `check-${String(at)}`,
      })),
    },
    files,
  };
}

const text = (name: string, content = 'x') => new File([content], name);
const setting = (input: string): Spot => ({ kind: 'input', input });
const cell = (row: number, input: string): Spot => ({ kind: 'run', row, input });
const one = (file: File) => ({ files: [file], folder: false });
const pathsOf = (file: StagedFile) => file.planned.map(({ path }) => path);

describe('a file chosen for a setting', () => {
  it('is saved under its own name, in the setting’s own folder', async () => {
    taskWithFiles();
    const staged = await stageFiles(
      PLACE,
      setting('checker'),
      one(text('checker.py')),
      cards('inputs: {checker: ""}'),
    );
    expect(staged.value).toBe('checker/checker.py');
    expect(pathsOf(staged)).toEqual(['checker/checker.py']);
  });

  it('named statement.md leaves the task’s statement alone', async () => {
    taskWithFiles();
    const staged = await stageFiles(
      PLACE,
      setting('notes'),
      one(text('statement.md')),
      cards('inputs: {notes: ""}'),
    );
    expect(staged.value).toBe('notes/statement.md');
    expect(staged.planned).toEqual([
      expect.objectContaining({ path: 'notes/statement.md', token: null }),
    ]);
  });

  it('keeps a folder’s own name and its files’ places inside it', async () => {
    taskWithFiles();
    const folder = await stageFiles(
      PLACE,
      setting('data'),
      { files: [inFolder('runner.py', 'run\n')], folder: true },
      cards('inputs: {data: ""}'),
    );
    expect(folder.value).toBe('data/mine/');
    expect(pathsOf(folder)).toEqual(['data/mine/runner.py']);
  });

  it('takes out what a folder of the same name held, but for what another place names', async () => {
    taskWithFiles();
    const folder = await stageFiles(
      PLACE,
      setting('pack'),
      { files: [inFolder('new.csv', '1\n')], folder: true },
      cards('inputs: {pack: "", other: pack/mine/kept.csv}'),
    );
    expect(folder.planned).toEqual([
      expect.objectContaining({ path: 'pack/mine/new.csv' }),
      { path: 'pack/mine/old.csv', token: 'token-pack/mine/old.csv', remove: true },
    ]);
  });

  it('leaves the files in a folder another place names inside the one it replaces', async () => {
    taskWithFiles();
    const folder = await stageFiles(
      PLACE,
      setting('pack'),
      one(text('new.csv')),
      cards('inputs: {pack: pack/, other: pack/mine/}'),
    );
    expect(pathsOf(folder)).toEqual(['pack/new.csv', 'pack/a.csv']);
  });

  it('takes each file out once when the folder it replaces is inside the new one', async () => {
    taskWithFiles();
    const loose = await stageFiles(
      PLACE,
      setting('pack'),
      { files: [text('b.csv')], folder: true },
      cards('inputs: {pack: pack/mine/}'),
    );
    expect(pathsOf(loose).filter((path) => path === 'pack/mine/old.csv')).toHaveLength(
      1,
    );
  });

  it('puts files dropped without a folder straight in the setting’s', async () => {
    taskWithFiles();
    const loose = await stageFiles(
      PLACE,
      setting('data'),
      { files: [text('a.csv'), text('b.csv')], folder: true },
      cards('inputs: {data: ""}'),
    );
    expect(loose.value).toBe('data/');
    expect(pathsOf(loose)).toEqual(['data/a.csv', 'data/b.csv']);
  });
});

describe('a file chosen again before the save', () => {
  it.each([
    {
      spot: setting('notes'),
      before: 'inputs: {notes: statement.md}',
      after: 'inputs: {notes: notes/a.txt}',
      path: 'notes/b.txt',
    },
    {
      spot: cell(0, 'notes'),
      before: 'runs: [{notes: statement.md}]',
      after: 'runs: [{notes: runs/1/notes/a.txt}]',
      path: 'runs/1/notes/b.txt',
    },
    {
      spot: { kind: 'check', check: 'check-0', input: 'notes', part: null } as const,
      before: 'checks: [{submit: {notes: statement.md}}]',
      after: 'checks: [{submit: {notes: checks/1/notes/a.txt}}]',
      path: 'checks/1/notes/b.txt',
    },
  ])(
    'replaces what $spot.kind named before the first, not the first',
    async ({ spot, before, after, path }) => {
      taskWithFiles();
      const first = await stageFiles(PLACE, spot, one(text('a.txt')), cards(before));
      const second = await stageFiles(
        PLACE,
        spot,
        one(text('b.txt')),
        cards(after, [first]),
      );
      expect(second.was).toBe('statement.md');
      expect(second.planned).toEqual([
        expect.objectContaining({ path, token: null }),
        { path: 'statement.md', token: 'token-statement.md', remove: true },
      ]);
    },
  );
});

describe('a file chosen for a run’s cell', () => {
  it('goes in its row’s and input’s own folder, so two rows picking input.txt keep two files', async () => {
    taskWithFiles();
    const two = cards('runs: [{input: ""}, {input: ""}]');
    const [first, second] = await Promise.all(
      [0, 1].map((row) =>
        stageFiles(PLACE, cell(row, 'input'), one(text('input.txt')), two),
      ),
    );
    expect(first?.value).toBe('runs/1/input/input.txt');
    expect(second?.value).toBe('runs/2/input/input.txt');
  });

  it('takes out the file it replaces, unless another cell or setting still names it', async () => {
    taskWithFiles();
    const answer = one(text('answer.txt'));
    const alone = await stageFiles(
      PLACE,
      cell(0, 'answer'),
      answer,
      cards('runs: [{answer: common.ans}]'),
    );
    expect(alone.planned).toContainEqual({
      path: 'common.ans',
      token: 'token-common.ans',
      remove: true,
    });
    for (const elsewhere of [
      'runs: [{answer: common.ans}, {answer: common.ans}]',
      'runs: [{answer: common.ans}]\ninputs: {model: common.ans}',
      'runs: [{answer: common.ans}]\nchecks: [{submit: {code: [x/a.py, common.ans]}}]',
    ]) {
      const shared = await stageFiles(
        PLACE,
        cell(0, 'answer'),
        answer,
        cards(elsewhere),
      );
      expect(pathsOf(shared)).toEqual(['runs/1/answer/answer.txt']);
    }
  });
});

describe('a place’s folder once rows or checks before it are gone', () => {
  it('moves a run’s file to the next number no other row names, never over its file', async () => {
    taskWithFiles();
    // Row 1 was removed: the row that was 2 is row 1 now and still names
    // runs/2/, and the row that was 3 is row 2.
    const staged = await stageFiles(
      PLACE,
      cell(1, 'input'),
      one(text('input.txt')),
      cards(`inputs: {spare: runs/3/input/input.txt}
runs: [{input: runs/2/input/input.txt}, {input: runs/3/input/input.txt}]`),
    );
    expect(staged.value).toBe('runs/4/input/input.txt');
    expect(pathsOf(staged)).toEqual(['runs/4/input/input.txt']);
  });

  it('keeps a run’s file in its own folder when only it names that folder', async () => {
    taskWithFiles();
    const staged = await stageFiles(
      PLACE,
      cell(1, 'input'),
      one(text('input.txt')),
      cards(`runs:
  - {input: "", answer: ""}
  - {input: runs/2/input/old.txt, answer: runs/2/answer/answer.txt}`),
    );
    expect(staged.value).toBe('runs/2/input/input.txt');
  });

  it.each([
    { others: ['checks/1/code/2/a.py'], at: 'checks/1/code/1/b.py' },
    { others: ['checks/1/code/1/a.py'], at: 'checks/2/code/1/b.py' },
    { others: ['checks/1/code/1/mine/'], at: 'checks/2/code/1/b.py' },
    {
      others: ['checks/1/code/1/mine/', 'checks/2/code/1/b.py'],
      at: 'checks/3/code/1/b.py',
    },
  ])(
    'gives a check the next number no other check names: $others named, $at',
    async ({ others, at }) => {
      taskWithFiles();
      const { values, files } = cards(`inputs: {code: {contestant: {parts: [{}, {}]}}}
checks: [${['', ...others].map((other) => `{submit: {code: ["${other}", ""]}}`).join(', ')}]`);
      const staged = await stageFiles(
        PLACE,
        { kind: 'check', check: 'check-0', input: 'code', part: 0 },
        one(text('b.py')),
        { values, files },
      );
      expect(staged.value).toBe(at);
    },
  );
});

describe('the files the task names besides one place', () => {
  it('counts a file once for each place naming it, less the one being replaced', () => {
    const { values } = cards(`inputs: {model: common.ans, spare: ""}
runs: [{answer: common.ans}, {answer: b.ans}]
checks: [{submit: {code: [x/a.py, common.ans]}}]`);
    expect([...namedElsewhere(values, cell(0, 'answer'))].sort()).toEqual([
      'b.ans',
      'common.ans',
      'x/a.py',
    ]);
    expect(namedElsewhere(values, cell(1, 'answer')).has('b.ans')).toBe(false);
  });
});

describe('an upload a setting would write', () => {
  it('is a single file for a file setting, and never one for a folder setting', () => {
    const checker = declared('checker', 'file');
    expect(uploadFits(checker, 'big.bin')).toBe(true);
    expect(uploadFits(checker, 'checker/big.bin')).toBe(false);
    expect(uploadFits(declared('data', 'folder'), 'big.bin')).toBe(false);
  });
});
