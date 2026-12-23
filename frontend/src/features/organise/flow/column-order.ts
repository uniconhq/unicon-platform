/** A box, or a slot that a wire skipping its column runs through. */
export type Item = {
  key: string;
  column: number;
  rows: number;
  /** Where it stands in its column before any wire is untangled. */
  order: (number | string)[];
};

export type End = { item: string; row: number };

/** A wire's part between `column` and the next. */
export type Segment = { from: End; to: End; column: number };

/** The keys of each column's items, from the top. */
type Columns = string[][];

const ROUNDS = 4;

function compare(a: (number | string)[], b: (number | string)[]): number {
  for (let at = 0; at < Math.max(a.length, b.length); at += 1) {
    const x = a[at];
    const y = b[at];
    if (x === y) continue;
    if (x === undefined) return -1;
    if (y === undefined) return 1;
    if (typeof x === 'number' && typeof y === 'number') return x - y;
    return String(x) < String(y) ? -1 : 1;
  }
  return 0;
}

function mean(values: number[]): number | null {
  return values.length === 0
    ? null
    : values.reduce((sum, value) => sum + value, 0) / values.length;
}

/**
 * The order each column's items stand in so that few wires cross. It sweeps
 * down the columns and back up a few times, each time moving an item towards
 * the middle of what it is joined to, and keeps the best order it met.
 */
export function orderColumns(
  items: ReadonlyMap<string, Item>,
  segments: readonly Segment[],
  count: number,
): { order: Columns; crossings: number } {
  /** How many rows down its column an end stands. */
  const rowIn = (columns: Columns) => {
    const top = new Map<string, number>();
    for (const keys of columns) {
      let rows = 0;
      for (const key of keys) {
        top.set(key, rows);
        rows += items.get(key)?.rows ?? 1;
      }
    }
    return (end: End) => (top.get(end.item) ?? 0) + end.row;
  };

  const crossingsOf = (columns: Columns) => {
    const row = rowIn(columns);
    return segments.reduce(
      (total, a, at) =>
        total +
        segments
          .slice(at + 1)
          .filter(
            (b) =>
              a.column === b.column &&
              (row(a.from) - row(b.from)) * (row(a.to) - row(b.to)) < 0,
          ).length,
      0,
    );
  };

  const swept = (columns: Columns, column: number, down: boolean): Columns => {
    const row = rowIn(columns);
    const before = (key: string) =>
      mean(segments.filter(({ to }) => to.item === key).map(({ from }) => row(from)));
    const after = (key: string) =>
      mean(segments.filter(({ from }) => from.item === key).map(({ to }) => row(to)));
    const keyed = (columns[column] ?? []).map((key, place) => ({
      key,
      place,
      first: down ? before(key) : after(key),
      second: down ? after(key) : before(key),
      order: items.get(key)?.order ?? [],
    }));
    // Only what has a wire on the side swept from moves; the rest keep their places.
    const moving = keyed
      .filter((entry) => entry.first !== null)
      .sort(
        (a, b) =>
          (a.first ?? 0) - (b.first ?? 0) ||
          (a.second ?? Infinity) - (b.second ?? Infinity) ||
          compare(a.order, b.order) ||
          a.place - b.place,
      )
      .values();
    const next = keyed.map((entry) =>
      entry.first === null ? entry.key : (moving.next().value?.key ?? entry.key),
    );
    return columns.with(column, next);
  };

  let order: Columns = Array.from({ length: count }, () => []);
  for (const item of [...items.values()].sort(
    (a, b) => compare(a.order, b.order) || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0),
  ))
    order[item.column]?.push(item.key);
  let crossings = crossingsOf(order);

  const inner = Array.from({ length: Math.max(count - 1, 0) }, (_, at) => at);
  let current = order;
  for (let round = 0; round < ROUNDS; round += 1)
    for (const down of [true, false]) {
      for (const at of down ? inner : inner.toReversed())
        current = swept(current, down ? at + 1 : at, down);
      const found = crossingsOf(current);
      if (found < crossings) [order, crossings] = [current, found];
    }
  return { order, crossings };
}
