import { hashKey } from '@tanstack/react-query';

/**
 * A settings file's values as the server reads and takes them: plain JSON,
 * the file's own keys, with leaderboards, their columns and a task's groups
 * and values as lists of named entries. A form reads its fields from them and
 * writes what changed back into a copy, which the server writes into the file.
 */
export type Values = Record<string, unknown>;
export type Path = (string | number)[];

let keyCount = 0;

/** A key for a new list entry, unique while the page is open. */
export function freshKey(prefix: string): string {
  keyCount += 1;
  return `${prefix}${String(keyCount)}`;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function valueAt(values: unknown, path: Path): unknown {
  let at: unknown = values;
  for (const step of path) {
    if (typeof step === 'number') {
      if (!Array.isArray(at)) return undefined;
      at = at[step];
    } else {
      if (!isRecord(at)) return undefined;
      at = at[step];
    }
  }
  return at;
}

export function textOf(value: unknown): string {
  if (value === undefined || value === null) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return JSON.stringify(value);
}

export function textAt(values: unknown, path: Path): string {
  return textOf(valueAt(values, path));
}

/**
 * Write one value at a path, making the mappings above it. `undefined`
 * removes the key; with `prune`, a mapping the removal left empty goes too,
 * down to (not including) the path's first `keep` steps.
 */
export function writeAt(
  values: Values,
  path: Path,
  value: unknown,
  { prune = false, keep = 1 }: { prune?: boolean; keep?: number } = {},
): void {
  const last = path.at(-1);
  if (last === undefined) return;
  if (value === undefined) {
    remove(values, path);
    if (!prune) return;
    for (let end = path.length - 1; end >= keep; end -= 1) {
      const above = valueAt(values, path.slice(0, end));
      if (!isRecord(above) || Object.keys(above).length > 0) return;
      remove(values, path.slice(0, end));
    }
    return;
  }
  let at: unknown = values;
  for (const step of path.slice(0, -1)) {
    const holder = at as Record<string | number, unknown>;
    if (!isRecord(holder[step]) && !Array.isArray(holder[step])) holder[step] = {};
    at = holder[step];
  }
  (at as Record<string | number, unknown>)[last] = value;
}

function remove(values: Values, path: Path): void {
  const holder = valueAt(values, path.slice(0, -1));
  const last = path.at(-1);
  if (Array.isArray(holder) && typeof last === 'number') holder.splice(last, 1);
  else if (isRecord(holder) && last !== undefined) delete holder[last];
}

/**
 * A finite number as YAML 1.2's core schema reads one, as the server does: a
 * decimal with an optional sign and exponent, or `0o` octal or `0x` hex.
 */
const CORE_NUMBER =
  /^([-+]?(\.\d+|\d+(\.\d*)?)([eE][-+]?\d+)?|0o[0-7]+|0x[0-9a-fA-F]+)$/;

/**
 * A number typed into a field: undefined when empty, NaN when it is not a
 * number, which the form shows as an error and will not save.
 */
export function numberOf(text: string): number | undefined {
  const trimmed = text.trim();
  if (trimmed === '') return undefined;
  if (!CORE_NUMBER.test(trimmed)) return Number.NaN;
  if (trimmed.startsWith('0o')) return parseInt(trimmed.slice(2), 8);
  return Number(trimmed);
}

/** The options written in a field, separated by commas. */
export function optionsOf(text: string): string[] {
  return text
    .split(',')
    .map((option) => option.trim())
    .filter((option) => option !== '');
}

/**
 * A value typed into a field whose type is not known: a number when it reads
 * as one, `true` or `false`, else the text. Empty is no value.
 */
export function scalarOf(text: string): string | number | boolean | undefined {
  const trimmed = text.trim();
  if (trimmed === '') return undefined;
  if (trimmed === 'true') return true;
  if (trimmed === 'false') return false;
  if (!DECIMAL.test(trimmed)) return text;
  const number = Number(trimmed);
  return Number.isFinite(number) ? number : text;
}

const DECIMAL = /^-?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/;

/**
 * A number field's value: none when empty, else the number, or the text when
 * it is not one, for the server to refuse.
 */
export function numberValue(text: string): number | string | undefined {
  const value = numberOf(text);
  if (value === undefined) return undefined;
  return Number.isFinite(value) ? value : text;
}

/**
 * What a whole-number field says of a text that is not one, such as "1,000",
 * and then the form will not save. An empty field is not set, and says nothing.
 */
export function wholeNumberProblem(text: string, example: string): string | undefined {
  const value = numberOf(text);
  return value === undefined || Number.isInteger(value)
    ? undefined
    : `Enter a whole number, such as ${example}.`;
}

export function copyOf<T>(values: T): T {
  return structuredClone(values);
}

/** Whether two parts of what the server gave say the same, whatever the order of their keys. */
export function same(one: unknown, other: unknown): boolean {
  return hashKey([one]) === hashKey([other]);
}

/** A named entry of a list the server gives for a keyed mapping. */
export type Named = Record<string, unknown>;

/** The entries of a named list, or none while the part is not one. */
export function entriesAt(values: unknown, path: Path): Named[] | null {
  const found = valueAt(values, path);
  if (found === undefined) return [];
  return Array.isArray(found) && found.every(isRecord) ? found : null;
}

/**
 * What holds a save back for each name given more than once, `named` said
 * of a name and `blank` of rows with none. A mapping keeps one entry per
 * name, so a card holds back a save that would lose one.
 */
export function namedTwice(
  names: readonly string[],
  named: (name: string) => string,
  blank: string,
): string[] {
  return [...new Set(names.filter((name, at) => names.indexOf(name) !== at))].map(
    (name) => (name === '' ? blank : named(name)),
  );
}
