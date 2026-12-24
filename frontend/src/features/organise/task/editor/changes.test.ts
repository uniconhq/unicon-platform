import { describe, expect, it } from 'vitest';
import { emptyInput, type TaskValues } from '../task-values';
import { changeLines } from './changes';
import { emptyShow, withMoment } from '../scoring/show';
import { emptyRow } from '../input-edits';

function task(overrides: Partial<TaskValues> = {}): TaskValues {
  return {
    name: 'Sum',
    workflow: 'unicon/classic@v6',
    inputs: [],
    runs: { inputs: [], rows: [] },
    scoreGroups: [],
    scoreValues: [],
    show: emptyShow(),
    checks: [],
    toolchains: [],
    max: '',
    rateCount: '',
    ratePer: '',
    cores: '',
    disk: '',
    ...overrides,
  };
}

const TITLES = new Map([['time_limit', 'Time limit']]);

describe('what a save of the task’s cards changes', () => {
  it('says nothing when nothing changed', () => {
    expect(changeLines(task(), task(), TITLES)).toEqual([]);
  });

  it('names each input by its title, and one given a new file once as such', () => {
    const was = task({
      inputs: [{ ...emptyInput('time_limit', 'value'), value: '1' }],
    });
    const now = task({
      inputs: [{ ...emptyInput('time_limit', 'value'), value: '2' }],
    });
    expect(changeLines(was, now, TITLES)).toEqual(['Inputs: Time limit']);
    expect(
      changeLines(was, now, TITLES, [{ kind: 'input', input: 'time_limit' }]),
    ).toEqual(['Inputs: Time limit, a new file']);
    expect(changeLines(was, task(), TITLES)).toEqual(['Inputs: Time limit removed']);
  });

  it('names a contestant’s input whose part is retitled', () => {
    const route = {
      ...emptyInput('route', 'details'),
      give: 'contestant' as const,
      parts: [{ title: 'Small', maxSize: '' }],
    };
    expect(
      changeLines(
        task({ inputs: [route] }),
        task({ inputs: [{ ...route, parts: [{ title: 'Big', maxSize: '' }] }] }),
        TITLES,
      ),
    ).toEqual(['Inputs: route']);
  });

  it('says the runs, the scoring, the checks and the submission rules, each once', () => {
    const now = task({
      runs: { inputs: ['input'], rows: [emptyRow(['input'])] },
      show: withMoment(emptyShow(), 'values', 'score', 'always', true),
      checks: [],
      max: '10',
    });
    expect(changeLines(task(), now, TITLES)).toEqual([
      'Runs',
      'Scoring',
      'Submissions',
    ]);
  });
});
