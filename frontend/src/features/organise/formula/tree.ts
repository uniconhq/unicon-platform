import { isRecord, numberOf } from '../shared/values';

/**
 * A block tree as the server stores it: a number is its exact text, a call is
 * `{block, ...inputs}`, and a leaf is one key (`value`, `text`, `run`, …).
 * `null` is the editor's `?`, which is not saved.
 */
export type Tree = string | null | { [key: string]: Tree | Tree[] | undefined };

/** A name as a formula writes it: each `-` as `_`. */
export function written(name: string): string {
  return name.replaceAll('-', '_');
}

const NAME_KEYS = new Set([
  'text',
  'value',
  'fact',
  'runs',
  'results',
  'name',
  'block',
  'column',
  'from',
  'program',
  'language',
]);

export function treeOf(value: unknown): Tree | null {
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  if (typeof value === 'string') return value;
  if (!isRecord(value)) return null;
  const tree: { [key: string]: Tree | Tree[] | undefined } = {};
  for (const [key, child] of Object.entries(value)) {
    if (Array.isArray(child)) {
      tree[key] = child.map((item) => treeOf(item) ?? null);
    } else {
      const read = treeOf(child);
      if (read !== null || child === null) tree[key] = read;
    }
  }
  return tree;
}

/**
 * A tree as the values hold it: a number leaf a number, a name text. A
 * fold's `weights` keys stay text; the server gives each the type of the
 * repeated value it names.
 */
export function formulaValue(tree: Tree, key: string | null = null): unknown {
  if (tree === null) return null;
  if (key === 'weights' && typeof tree === 'object') return weightsValue(tree);
  if (typeof tree === 'string') {
    if (NAME_KEYS.has(key ?? '')) return tree;
    const number = numberOf(tree);
    return number !== undefined && Number.isFinite(number) ? number : tree;
  }
  const written: Record<string, unknown> = {};
  for (const [child, value] of Object.entries(tree)) {
    if (value === undefined) continue;
    written[child] = Array.isArray(value)
      ? value.map((item) => formulaValue(item, child))
      : formulaValue(value, child);
  }
  return written;
}

/** A fold's weights: each input's table of its values, as text, to their weights. */
function weightsValue(tree: { [key: string]: Tree | Tree[] | undefined }): unknown {
  const written: Record<string, unknown> = {};
  for (const [input, table] of Object.entries(tree)) {
    if (table === undefined) continue;
    if (table === null || typeof table !== 'object' || Array.isArray(table)) {
      written[input] = Array.isArray(table)
        ? table.map((item) => formulaValue(item))
        : formulaValue(table);
      continue;
    }
    written[input] = Object.fromEntries(
      Object.entries(table).map(([value, weight]) => [
        value,
        Array.isArray(weight) || weight === undefined ? null : formulaValue(weight),
      ]),
    );
  }
  return written;
}
