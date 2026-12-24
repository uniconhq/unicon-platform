import { inParts, partName } from '../input-parts';
import type { InputValues, PartValues, RunValues, RunsValues } from '../task-values';

export type ScoreGroup = {
  key: string;
  name: string;
  /** Each repeated input it picks on, and the values that count (one, or any of several). */
  picks: Record<string, string[]>;
  /** An empty pick matches no run, and is sent as `{}` for the server to refuse. */
  none: boolean;
  /**
   * Its runs, by `RunRow.id`, while an edit has made one of them the same as a
   * run outside it, which no pick tells apart, for the next edit to go by.
   */
  runs?: string[];
};

/** One run the groups pick among, in the order of `runs`. */
export type RunRow = {
  id: string;
  title: string;
  /** Each input the run gives, a contestant's by its part's number. */
  cells: Record<string, string>;
};

/** What the one run a submission makes is called, while no input repeats. */
export const ONE_RUN = 'The one run';

/** The runs, one for each row, or the one run while no input repeats. */
export function runRows(runs: RunsValues, inputs: readonly InputValues[]): RunRow[] {
  if (runs.inputs.length === 0) return [{ id: '0', title: ONE_RUN, cells: {} }];
  const parts = new Map(inParts(inputs).map((input) => [input.id, input.parts]));
  return runs.rows.map((row, index) => ({
    id: String(index),
    title: runName(row, runs.inputs, parts),
    cells: row.cells,
  }));
}

/** A run's files, values and parts in input order. */
function runName(
  row: RunValues,
  inputs: readonly string[],
  parts: ReadonlyMap<string, PartValues[]>,
): string {
  const cells = inputs.flatMap((input) => {
    const value = row.cells[input] ?? '';
    const given = parts.get(input);
    if (value === '') return [];
    return given === undefined
      ? [value]
      : [partName(Number(value), given[Number(value) - 1])];
  });
  return cells.join(', ') || 'No files or values yet';
}

/** The inputs set for each run and the runs they make. */
export type TableRuns = { inputs: readonly string[]; rows: RunRow[] };

export function ticksOf(group: ScoreGroup, table: TableRuns): boolean[] {
  return table.rows.map(
    (row) =>
      !(group.none && Object.keys(group.picks).length === 0) &&
      table.inputs.every((input) => {
        const picked = group.picks[input];
        return picked === undefined || picked.includes(row.cells[input] ?? '');
      }),
  );
}

/** Change a row’s picks, then let the existing writer canonicalise matching runs. */
export function withTick(
  group: ScoreGroup,
  table: TableRuns,
  row: number,
  on: boolean,
  runs: RunRow[],
): ScoreGroup {
  const ticks = ticksOf(group, table);
  const rows = table.rows;
  const selected = rows.filter((_, index) => (index === row ? on : ticks[index]));
  const picks = { ...group.picks };
  for (const input of table.inputs) {
    if (selected.length === rows.length) delete picks[input];
    else picks[input] = [...new Set(selected.map((each) => each.cells[input] ?? ''))];
  }
  // A table can contain overlapping rows that input-value picks cannot
  // distinguish. Removing a row drops the smallest shared value set that
  // contains it, so the requested checkbox always turns off.
  const removed = rows[row];
  if (
    !on &&
    removed !== undefined &&
    table.inputs.every(
      (input) =>
        picks[input] === undefined || picks[input].includes(removed.cells[input] ?? ''),
    )
  ) {
    const input = [...table.inputs].sort((left, right) => {
      const count = (id: string) =>
        selected.filter((each) => each.cells[id] === removed.cells[id]).length;
      return count(left) - count(right);
    })[0];
    if (input !== undefined) {
      const value = removed.cells[input] ?? '';
      picks[input] = (
        picks[input] ?? rows.map((each) => each.cells[input] ?? '')
      ).filter((each) => each !== value);
    }
  }
  const candidate = { ...group, picks, none: false };
  const matched = runs.filter((run) => inGroup(run, candidate));
  const canonical = pickFor(runs, new Set(matched.map((run) => run.id)));
  if (canonical === null)
    throw new Error('Matching a pick must produce a representable group.');
  return {
    ...group,
    picks: matched.length === 0 ? picks : canonical,
    none: matched.length === 0,
    runs: undefined,
  };
}

/**
 * The groups once the runs' cells change from `before` to `after`, each with
 * the runs it had: groups pick runs by their values, so the picks move as the
 * values do. Where no pick tells its runs from others, only the run edited
 * joins or leaves, until an edit that does.
 */
export function groupsFollowing(
  groups: ScoreGroup[],
  before: RunsValues,
  after: RunsValues,
): ScoreGroup[] {
  if (before.inputs.join() !== after.inputs.join()) return groups;
  const was = before.rows;
  const now = after.rows.map((row, index) => ({
    ...row,
    id: String(index),
    title: '',
  }));
  // Where each run is now: only taking one out, here -1, moves the others.
  const places = was.map((row, index) =>
    after.rows.length < was.length ? after.rows.indexOf(row) : index,
  );

  /** What the runs whose `input` was picked by `values` have there now. */
  const moved = (input: string, values: string[]) => {
    const had = was.map((row) => row.cells[input] ?? '');
    const next = values.flatMap((value) => {
      const kept = had.flatMap((each, index) =>
        each === value ? (now[places[index] ?? -1]?.cells[input] ?? []) : [],
      );
      return kept.length === 0 ? [value] : kept;
    });
    // A value a run outside the group already has would bring that run in.
    return [...new Set(next)].filter(
      (value) => values.includes(value) || !had.includes(value),
    );
  };

  return groups.map((given) => {
    const { runs, ...group } = given;
    const held = new Set(
      was.flatMap((row, index) =>
        (runs?.includes(String(index)) ?? inGroup(row, group))
          ? [String(places[index])]
          : [],
      ),
    );
    held.delete('-1');
    if (held.size === 0) return group;
    const picks = Object.fromEntries(
      Object.entries(group.picks).map(([input, values]) => [
        input,
        moved(input, values),
      ]),
    );
    if (now.every((row) => inGroup(row, { ...group, picks }) === held.has(row.id)))
      return { ...group, picks };
    const apart = pickFor(now, held);
    return apart === null
      ? { ...group, picks, runs: [...held] }
      : { ...group, picks: apart };
  });
}

/** A pick with no inputs matches every run. */
export function inGroup(row: RunValues, group: ScoreGroup): boolean {
  if (group.none && Object.keys(group.picks).length === 0) return false;
  return Object.entries(group.picks).every(([input, values]) =>
    values.includes(row.cells[input] ?? ''),
  );
}

/**
 * The pick that matches exactly `selected`, or null when no pick does: a
 * group's inputs are crossed, so a set of runs that is not a rectangle has
 * no pick.
 */
function pickFor(
  rows: RunRow[],
  selected: ReadonlySet<string>,
): Record<string, string[]> | null {
  const chosen = rows.filter((row) => selected.has(row.id));
  if (chosen.length === 0) return {};
  const inputs = [...new Set(rows.flatMap((row) => Object.keys(row.cells)))];
  const picks: Record<string, string[]> = {};
  for (const input of inputs) {
    const values = [...new Set(chosen.map((row) => row.cells[input] ?? ''))];
    const every = [...new Set(rows.map((row) => row.cells[input] ?? ''))];
    if (
      values.length === every.length &&
      values.every((value) => every.includes(value))
    )
      continue;
    picks[input] = values;
  }
  if (Object.keys(picks).length === 0) {
    const input = inputs.find((input) =>
      rows.every((row) => row.cells[input] !== undefined),
    );
    if (input !== undefined)
      picks[input] = [...new Set(rows.map((row) => row.cells[input] ?? ''))];
  }
  const matched = rows.filter((row) =>
    Object.entries(picks).every(([input, values]) =>
      values.includes(row.cells[input] ?? ''),
    ),
  );
  return matched.length === chosen.length ? picks : null;
}
