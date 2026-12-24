import type { DeclaredInput } from '@/api/schema';
import { inParts } from './input-parts';
import type { ScoreGroup } from './scoring/groups';
import type { CheckDraft } from './scoring/scoring-values';
import {
  emptyInput,
  typedAs,
  type Give,
  type PartValues,
  type RunValues,
  type RunsValues,
  type TaskValues,
} from './task-values';

/**
 * A change to an input, with what else of the task moves with it: a column of
 * the runs, the groups that pick by it, and what checks submit for it.
 */

/** One new run, every cell not set but those of `parted`, which name part 1. */
export function emptyRow(
  inputs: readonly string[],
  parted: readonly string[] = [],
): RunValues {
  return {
    cells: Object.fromEntries(inputs.map((id) => [id, parted.includes(id) ? '1' : ''])),
  };
}

function withColumn(runs: RunsValues, id: string, value = ''): RunsValues {
  return {
    inputs: [...runs.inputs, id],
    rows:
      runs.rows.length === 0
        ? [{ cells: { [id]: value } }]
        : runs.rows.map((row) => ({ cells: { ...row.cells, [id]: value } })),
  };
}

export function withoutColumn(runs: RunsValues, id: string): RunsValues {
  return {
    inputs: runs.inputs.filter((item) => item !== id),
    rows: runs.rows.map((row) => {
      const cells = { ...row.cells };
      delete cells[id];
      return { cells };
    }),
  };
}

/**
 * `runs` once part `number` of `id` is gone: a row that ran it names none,
 * and a later part's number moves down one, so it names the same part.
 */
function withoutPart(runs: RunsValues, id: string, number: number): RunsValues {
  return {
    ...runs,
    rows: runs.rows.map((row) => ({
      cells: { ...row.cells, [id]: movedPart(row.cells[id] ?? '', number) ?? '' },
    })),
  };
}

/** `number` moved as a part's number moves once part `removed` is gone, null for that part. */
function movedPart(number: string, removed: number): string | null {
  const named = Number(number);
  if (!Number.isInteger(named) || named < removed) return number;
  return named === removed ? null : String(named - 1);
}

/**
 * Groups once part `removed` of `id` is gone, their picks moved as
 * `withoutPart` moves the runs; with none removed, every pick of `id` goes.
 */
function groupsWithoutPart(
  groups: ScoreGroup[],
  id: string,
  removed?: number,
): ScoreGroup[] {
  return groups.map((group) => {
    const picks = { ...group.picks };
    const kept =
      removed === undefined
        ? []
        : (picks[id] ?? []).flatMap((value) => movedPart(value, removed) ?? []);
    if (kept.length === 0) delete picks[id];
    else picks[id] = kept;
    return id in group.picks ? { ...group, picks, runs: undefined } : group;
  });
}

/**
 * Checks once part `removed` of `id` is gone, its value out of each list;
 * with none removed, all they submit for it goes.
 */
function checksWithoutPart(
  checks: CheckDraft[],
  id: string,
  removed?: number,
): CheckDraft[] {
  return checks.map((check) => {
    const { [id]: given, ...submit } = check.submit;
    if (removed !== undefined && Array.isArray(given))
      submit[id] = given.filter((_, index) => index !== removed - 1);
    return { ...check, submit };
  });
}

/** The input given by someone else: the task, the contestant, or each run, as a column.
 * */
export function givenBy(values: TaskValues, id: string, give: Give): TaskValues {
  const cleared = withoutColumn(values.runs, id);
  return {
    ...values,
    inputs: values.inputs.map((input) =>
      input.id === id
        ? {
            ...input,
            give,
            kind: give === 'contestant' ? 'details' : 'value',
            parts: [],
          }
        : input,
    ),
    runs: give === 'per-run' ? withColumn(cleared, id) : cleared,
    scoreGroups: groupsWithoutPart(values.scoreGroups, id),
    checks: checksWithoutPart(values.checks, id),
  };
}

/**
 * A contestant's input in `parts`, `removed` the number of one taken out. In
 * parts it is a column of the runs, every row first naming part 1; the runs,
 * groups and checks name parts by number, so they move as the numbers do.
 */
export function withParts(
  values: TaskValues,
  id: string,
  parts: PartValues[],
  removed?: number,
): TaskValues {
  const inputs = values.inputs.map((input) =>
    input.id === id ? { ...input, parts } : input,
  );
  if (parts.length === 0) {
    return {
      ...values,
      inputs,
      runs: withoutColumn(values.runs, id),
      scoreGroups: groupsWithoutPart(values.scoreGroups, id),
      checks: checksWithoutPart(values.checks, id),
    };
  }
  if (!values.runs.inputs.includes(id))
    return { ...values, inputs, runs: withColumn(values.runs, id, '1') };
  if (removed === undefined) return { ...values, inputs };
  return {
    ...values,
    inputs,
    runs: withoutPart(values.runs, id, removed),
    scoreGroups: groupsWithoutPart(values.scoreGroups, id, removed),
    checks: checksWithoutPart(values.checks, id, removed),
  };
}

/**
 * The task moved to a workflow declaring `declared`: each input as it is here,
 * or, where the workflow left had none of that name, as the task has it
 * `saved`, in the new workflow's own types. What the runs, groups and checks
 * hold for an input it has not, or no longer in parts, goes.
 */
export function forWorkflow(
  values: TaskValues,
  saved: TaskValues,
  declared: DeclaredInput[],
): TaskValues {
  const held = new Map(
    [...saved.inputs, ...values.inputs].map((each) => [each.id, each]),
  );
  const types = new Map(declared.map(({ id, type }) => [id, type]));
  const inputs = [...new Set([...held.keys(), ...types.keys()])].flatMap((id) => {
    const type = types.get(id);
    return type === undefined
      ? []
      : [typedAs(held.get(id) ?? emptyInput(id, 'value'), type)];
  });
  const parted = inParts(inputs);
  const unparted = inParts(values.inputs).filter(
    ({ id }) => !parted.some((input) => input.id === id),
  );
  const gone = [...values.inputs.map(({ id }) => id), ...values.runs.inputs].filter(
    (id) =>
      !declared.some((found) => found.id === id) ||
      unparted.some((input) => input.id === id),
  );
  const back = inputs.filter(
    ({ id, give, parts }) =>
      (give === 'per-run' || parts.length > 0) && !values.runs.inputs.includes(id),
  );
  const runs = back.reduce(
    (left, { id, parts }) => withColumn(left, id, parts.length > 0 ? '1' : ''),
    values.runs,
  );
  return gone.reduce(
    (left, id) => ({
      ...left,
      runs: withoutColumn(left.runs, id),
      scoreGroups: groupsWithoutPart(left.scoreGroups, id),
      checks: checksWithoutPart(left.checks, id),
    }),
    { ...values, inputs, runs },
  );
}
