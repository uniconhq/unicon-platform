import { describe, expect, it } from 'vitest';
import { lookOf } from './statuses';

describe('a status’s colours', () => {
  it('never shows a finished grading like one still waiting', () => {
    const waiting = (['queued', 'dispatched', 'submitted'] as const).map(
      (status) => lookOf(status).colors,
    );
    for (const finished of ['graded', 'done'] as const) {
      expect(lookOf(finished).colors).toBe('blue');
      expect(waiting).not.toContain(lookOf(finished).colors);
    }
    expect(new Set(waiting)).toEqual(new Set(['grey']));
  });

  it('shows one held up or ended without a result as a warning', () => {
    for (const trouble of ['delayed', 'cancelled', 'over_limit'] as const) {
      expect(lookOf(trouble).colors, trouble).toBe('amber');
    }
  });
});
