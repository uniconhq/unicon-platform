import { describe, expect, it } from 'vitest';
import { formatExact } from './exact';

/** The number a locale writes so. */
const written = (value: number, decimals = 4) =>
  new Intl.NumberFormat(undefined, { maximumFractionDigits: decimals }).format(value);

describe('formatExact', () => {
  it('rounds half away from zero and drops trailing zeros', () => {
    expect(formatExact('2.675', 2)).toBe(written(2.68));
    expect(formatExact('-2.675', 2)).toBe(written(-2.68));
    expect(formatExact('82.50')).toBe(written(82.5));
    expect(formatExact('9.995', 2)).toBe(written(10));
    expect(formatExact('0.0004', 3)).toBe(written(0));
    expect(formatExact('-0.0004', 3)).toBe(written(0));
    expect(formatExact('141', 2)).toBe(written(141));
  });

  it('shows a third of 85 to four decimals', () => {
    expect(formatExact('28.33333333333333333333333333')).toBe(written(28.3333));
  });

  it('groups the whole part and keeps every digit past what a float holds', () => {
    expect(formatExact('1234567.25')).toBe(written(1234567.25));
    expect(formatExact('-1234567')).toBe(written(-1234567));
    expect(formatExact('100000000000000000001.25', 1)).toBe(
      `${new Intl.NumberFormat().format(100000000000000000001n)}${
        new Intl.NumberFormat().formatToParts(0.5)[1]?.value ?? '.'
      }3`,
    );
  });
});
