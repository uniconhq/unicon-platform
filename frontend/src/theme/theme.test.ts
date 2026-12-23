import { describe, expect, it } from 'vitest';
import { theme, uniconTokens } from './theme';

describe('theme', () => {
  it('never uses the brand pink for a status', () => {
    const sunset = new Set(theme.colors?.sunset ?? []);
    for (const [name, pair] of Object.entries(uniconTokens.status)) {
      for (const scheme of ['dark', 'light'] as const) {
        for (const color of pair[scheme]) {
          expect(sunset.has(color), `${name}.${scheme} ${color}`).toBe(false);
        }
      }
    }
  });
});
