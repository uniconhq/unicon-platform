import { describe, expect, it } from 'vitest';
import { fileLabel, taskPlace, taskPlaceOf } from './places';

const TITLES = new Map([
  ['time_limit', 'Time limit'],
  ['checker', 'Checker'],
  ['runs', 'Tests to run'],
]);
const PAGE = '/orgs/acme/contests/spring/tasks/sum';

describe('where a refused setting or file of the task is changed', () => {
  it.each([
    [['name'], 'Settings: Title', `${PAGE}/settings?field=name`],
    [['workflow'], 'Workflow', `${PAGE}?card=workflow&field=workflow`],
    [
      ['steps', 1, 'with', 'binary'],
      'Workflow',
      `${PAGE}?card=workflow&field=workflow`,
    ],
    [['inputs'], 'Inputs', `${PAGE}?card=inputs`],
    [
      ['inputs', 'time_limit'],
      'Inputs: Time limit',
      `${PAGE}?card=inputs&field=time_limit`,
    ],
    [
      ['inputs', 'language', 'options'],
      'Inputs: language',
      `${PAGE}?card=inputs&field=language`,
    ],
    [
      ['submissions', 'rate', 'per'],
      'Submissions: Length of the window',
      `${PAGE}?card=submissions&field=per`,
    ],
    [
      ['submissions', 'max'],
      'Submissions: Most submissions',
      `${PAGE}?card=submissions&field=max`,
    ],
    [['runs', 1, 'input'], 'Runs, row 2: input', `${PAGE}?card=runs&field=run-1-input`],
    [['runs', 1], 'Runs, row 2', `${PAGE}?card=runs`],
    [
      ['scoring', 'values', 'first_failed', 'of', 0],
      'Scoring: first_failed',
      `${PAGE}?card=scoring&field=value-first_failed`,
    ],
    [
      ['scoring', 'values', ''],
      'Scoring: a value with no name',
      `${PAGE}?card=scoring&field=value-`,
    ],
    [
      ['scoring', 'groups', 'small'],
      'Scoring: small',
      `${PAGE}?card=scoring&field=group-small`,
    ],
    [
      ['scoring', 'groups', ''],
      'Scoring: a group with no name',
      `${PAGE}?card=scoring&field=group-`,
    ],
    [
      ['checks', 0, 'expect', 'score'],
      'Checks: check 1',
      `${PAGE}?card=checks&field=check-0`,
    ],
    [['environment'], 'Toolchains', `${PAGE}?card=environment`],
    [
      ['environment', 'python', 'version'],
      'Toolchains: python',
      `${PAGE}?card=environment&field=toolchain-python`,
    ],
    [['statement.md'], 'Statement', `${PAGE}?card=statement`],
    [['public/diagram.png'], 'Statement', `${PAGE}?card=statement`],
    // A problem of the whole task.
    [[], 'The task', PAGE],
  ])('%j is %s', (path, label, to) => {
    expect(taskPlaceOf('acme', 'spring', 'sum', TITLES)(path)).toEqual({
      label,
      to,
    });
  });

  it('places a problem of no one setting on the whole task, guessing no card', () => {
    expect(taskPlace([]).card).toBe('task');
    expect(taskPlace(['checker/checker.py'], TITLES).card).toBe('task');
  });
});

describe('a file a save writes or takes out, in words', () => {
  it.each([
    ['checker/checker.py', 'Inputs: Checker'],
    ['checker/lib/util.h', 'Inputs: Checker'],
    ['runs/2/input/1.in', 'Runs, row 2: input'],
    ['checks/1/code/solution.py', 'Checks: check 1'],
    ['statement.md', 'Statement'],
    ['public/diagram.png', 'Statement'],
    ['notes/plan.txt', 'notes/plan.txt'],
  ])('%s is %s', (path, label) => {
    expect(fileLabel(path, TITLES)).toBe(label);
  });
});
