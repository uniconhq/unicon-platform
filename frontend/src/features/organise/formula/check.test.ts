import { describe, expect, it } from 'vitest';
import { checked } from '@/test/formulas';
import {
  CHECKING,
  saveBlocker,
  placeKey,
  type FormulaPlace,
  type LineCheck,
} from './check';

const HERE: FormulaPlace = { where: 'task' };
const THERE: FormulaPlace = { where: 'leaderboard' };
const WHAT = 'The formula of “total”';

const failed: LineCheck = {
  state: 'failed',
  reason: 'Cannot reach Unicon.',
  retry: () => {},
};

function answered(text: string, tree: unknown, place = HERE): LineCheck {
  return {
    state: 'answered',
    answer: {
      ...checked(text, {
        tree,
        problems: tree === null ? [{ at: [2, 2], text: 'Something goes here.' }] : [],
      }),
      text,
      at: placeKey(place),
    },
  };
}

describe('what a line holds a save back by', () => {
  it('is nothing for a blank line, or one as read', () => {
    expect(
      saveBlocker(WHAT, { text: '', built: 'x' }, null, HERE, undefined),
    ).toBeNull();
    expect(saveBlocker(WHAT, { text: '1', built: '1' }, '1', HERE, failed)).toBeNull();
  });

  it('waits while an edited line, or one whose place changed, is checked', () => {
    const checking: LineCheck = { state: 'checking' };
    expect(saveBlocker(WHAT, { text: '2', built: '1' }, '1', HERE, checking)).toBe(
      CHECKING,
    );
    const moved = { text: '2', built: '2', at: placeKey(THERE) };
    expect(saveBlocker(WHAT, moved, '2', HERE, checking)).toBe(CHECKING);
    expect(saveBlocker(WHAT, moved, '2', THERE, checking)).toBeNull();
  });

  it('is the server’s words for a line it cannot read', () => {
    const line = { text: '1 +', built: '1 +', at: placeKey(HERE) };
    expect(saveBlocker(WHAT, line, null, HERE, answered('1 +', null))).toBe(
      'The formula of “total” cannot be read: Something goes here.',
    );
  });

  it('is a failed check only while the line has no tree from its text', () => {
    expect(saveBlocker(WHAT, { text: '2', built: '1' }, '1', HERE, failed)).toBe(
      'The formula of “total” could not be checked: Cannot reach Unicon. Check it again on its line.',
    );
    const moved = { text: '2', built: '2', at: placeKey(THERE) };
    expect(saveBlocker(WHAT, moved, '2', HERE, failed)).toBeNull();
  });

  it('says an edited line cannot be checked while its place is not known', () => {
    expect(
      saveBlocker(WHAT, { text: '2', built: '1' }, '1', null, { state: 'unasked' }),
    ).toBe('The formula of “total” cannot be checked until what it reads is known.');
    const built = { text: '2', built: '2', at: placeKey(THERE) };
    expect(saveBlocker(WHAT, built, '2', null, { state: 'unasked' })).toBeNull();
  });
});
