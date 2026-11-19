import { describe, expect, it } from 'vitest';
import {
  overLimitSentence,
  reportLabel,
  shownPath,
  submissionsWords,
  keyLine,
} from './scored-text';

describe('a run’s test', () => {
  it('shows its inputs, a number by its name and a file by its name', () => {
    expect(keyLine({ route: 'hidden/route.txt', seed: 2 })).toBe('route.txt · seed 2');
  });

  it('names a column shown as a file or a folder by its name', () => {
    expect(keyLine({ input: { file: 'tests/1.in' }, data: { folder: 'grids' } })).toBe(
      '1.in · grids/',
    );
    expect(shownPath({ folder: 'grids' })).toEqual({ path: 'grids', folder: true });
    expect(shownPath(2)).toBeNull();
  });
});

describe('a shown output', () => {
  it('names it by its title, with its unit when it has one', () => {
    expect(reportLabel('Run time', 'ms')).toBe('Run time (ms)');
    expect(reportLabel('score', null)).toBe('score');
  });
});

describe('a submission over the task’s limit (#445)', () => {
  it('counts the limit in submissions, one or many', () => {
    expect(submissionsWords(1)).toBe('1 submission');
    expect(submissionsWords(10)).toBe('10 submissions');
  });

  it('says one sentence, to the entrant or of them, with the limit or without it', () => {
    expect(overLimitSentence('you', 10)).toBe(
      'Not graded: you had reached the limit of 10 submissions for this task.',
    );
    expect(overLimitSentence('the entrant', 1)).toBe(
      'Not graded: the entrant had reached the limit of 1 submission for this task.',
    );
    expect(overLimitSentence('the entrant', null)).toBe(
      'Not graded: the entrant had reached the limit of submissions for this task.',
    );
  });
});
