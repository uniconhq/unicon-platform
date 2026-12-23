import { describe, expect, it } from 'vitest';
import type { Submission } from '@/api/schema';
import type { GradingResult } from '@/api/types';
import { justFinished, readAgainIn, resultLine } from './grading';

const NOW = new Date('2026-09-26T10:10:00Z');

const done: GradingResult = {
  id: 'g',
  attempt: 1,
  status: 'graded',
  reason: null,
  limit: null,
  compiled: null,
  once: { reports: {}, outcomes: {}, texts: {} },
  inputs: {},
  reveal_at: null,
  run_values: [],
  runs: [],
};

function submitted(secondsAgo: number, status: 'grading' | 'graded'): Submission {
  return {
    number: 1,
    submitted_at: new Date(NOW.getTime() - secondsAgo * 1000).toISOString(),
    grading: { ...done, status },
  };
}

describe('submissions read again', () => {
  it('says a cancelled grading is finished', () => {
    const cancelled: Submission = {
      ...submitted(3, 'grading'),
      grading: { ...done, status: 'cancelled', reason: 'The checker crashed.' },
    };
    expect(
      justFinished([submitted(3, 'grading')], [cancelled]).map((found) => found.number),
    ).toEqual([1]);
  });

  it('says a delayed grading is finished only once it is graded, as Unicon tries it again by itself', () => {
    const delayed: Submission = {
      ...submitted(600, 'grading'),
      grading: { ...done, status: 'delayed' },
    };
    expect(
      justFinished([submitted(600, 'grading')], [delayed]).map((found) => found.number),
    ).toEqual([]);
    expect(
      justFinished([delayed], [submitted(600, 'graded')]).map((found) => found.number),
    ).toEqual([1]);
  });

  it('are read when the task reveals, and soon again while a reveal is due', () => {
    const revealing = (seconds: number): Submission => ({
      ...submitted(3, 'graded'),
      grading: {
        ...done,
        reveal_at: new Date(NOW.getTime() + seconds * 1000).toISOString(),
      },
    });
    expect(readAgainIn(revealing(50), NOW)).toBe(50_000);
    expect(readAgainIn([revealing(50), revealing(20)], NOW)).toBe(20_000);
    expect(readAgainIn(revealing(-1), NOW)).toBe(5_000);
    // Past about 24.8 days a timer overflows and fires at once.
    expect(readAgainIn(revealing(30 * 24 * 3600), NOW)).toBe(60_000);
  });

  it('are read every 30 seconds while one is unfinished, and not once all are finished', () => {
    expect(readAgainIn(submitted(3, 'grading'), NOW)).toBe(30_000);
    expect(readAgainIn([submitted(9, 'graded'), submitted(3, 'grading')], NOW)).toBe(
      30_000,
    );
    expect(readAgainIn([submitted(3, 'graded')], NOW)).toBe(false);
    expect(readAgainIn(undefined, NOW)).toBe(false);
  });
});

describe('what a submission came to, in its row', () => {
  const run = {
    group: 'all',
    place: 1,
    id: null,
    dropped: false,
    key: {},
    state: null,
    reports: [],
    outcomes: [],
    texts: {},
  };
  const value = {
    name: 'score',
    number: null,
    text: null,
    outcome: null,
    waiting: false,
    self_reported: false,
    show: null,
    facts: null,
    runs: null,
    values: null,
    error: null,
  };

  it('is nothing with no grading or nothing of it shown', () => {
    expect(resultLine(null)).toBe('');
    expect(resultLine(done)).toBe('');
  });

  it('says it did not compile before anything else', () => {
    expect(resultLine({ ...done, compiled: 0, runs: [run] })).toBe('Did not compile');
  });

  it('says each value it is shown, by name', () => {
    expect(
      resultLine({
        ...done,
        compiled: 1,
        runs: [run],
        run_values: [
          { ...value, number: '7' },
          { ...value, name: 'note', text: 'fast' },
          { ...value, name: 'verdict', outcome: { word: 'accepted', colour: 'green' } },
          { ...value, name: 'style', waiting: true },
          { ...value, name: 'bonus' },
        ],
      }),
    ).toBe(
      'score: 7 · note: fast · verdict: accepted · style: being checked · bonus: –',
    );
  });

  it('is nothing when it is shown runs but no value', () => {
    expect(resultLine({ ...done, runs: [run] })).toBe('');
  });
});
