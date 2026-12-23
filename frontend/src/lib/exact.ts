// The API sends numbers as decimal strings so no float loses digits; they are
// rounded only here, for display.

/** A number as the server takes one typed: plain digits, such as `7.5`. */
export const PLAIN_DECIMAL = /^-?\d+(\.\d+)?$/;

/**
 * In the reader's locale, rounded half away from zero. The browser reads the
 * text itself, so a number past a float shows whole.
 */
export function formatExact(exact: string, decimals = 4): string {
  return new Intl.NumberFormat(undefined, {
    maximumFractionDigits: decimals,
    signDisplay: 'negative',
  }).format(exact as Intl.StringNumericLiteral);
}
