import { describe, expect, it } from 'vitest';
import type { TaskStanding } from '@/api/schema';
import { formatDateTime } from '@/lib/time';
import { taskMay } from '@/test/may';
import { timelineSentence } from './timeline';

describe("a task's timeline as one line", () => {
  const standing: TaskStanding = {
    task: { name: 'sum' },
    label: 'A',
    withdrawn: false,
    submissions: 0,
    take_out: 'remove',
    marks: null,
    state: {
      head: 'a',
      latest: null,
      draft: false,
      errors: [],
      statement_written: false,
      head_statement_written: false,
      missing: [],
      toolchains: {},
      results: { history: [], released: false },
      may: taskMay('admin'),
    },
    timeline: {
      release_at: '2026-10-01T09:00:00Z',
      due: '2026-10-02T09:00:00Z',
      closes: '2026-10-03T09:00:00Z',
    },
  };

  it('says the contest’s own times as such, and each other time as itself', () => {
    expect(
      timelineSentence(
        standing,
        { start: '2026-10-01T09:00:00Z', end: '2026-10-05T09:00:00Z' },
        null,
      ),
    ).toBe(
      `opens with the contest; due ${formatDateTime('2026-10-02T09:00:00Z')}; closes ${formatDateTime('2026-10-03T09:00:00Z')}`,
    );
  });

  it('says a task open for the whole contest in so many words', () => {
    expect(
      timelineSentence(
        { ...standing, timeline: { ...standing.timeline, due: null } },
        { start: '2026-10-01T09:00:00Z', end: '2026-10-03T09:00:00Z' },
        null,
      ),
    ).toBe('open for the whole contest');
  });

  it('says when a task is open, and the marks a leaderboard counts', () => {
    expect(
      timelineSentence(
        { ...standing, timeline: { ...standing.timeline, due: null } },
        null,
        '1',
      ),
    ).toBe(
      `opens ${formatDateTime('2026-10-01T09:00:00Z')}; closes ${formatDateTime('2026-10-03T09:00:00Z')}; a contestant may mark up to 1 submission`,
    );
  });
});
