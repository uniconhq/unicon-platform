import type { FormulaScope } from '../../formula/pieces';
import { isRecord, textOf } from '../../shared/values';
import type { ScoreGroup } from './groups';
import type { ScoreValue } from './scoring-values';

/** Facts a value may read, each by what pages call it. Each is a number. */
export const FACTS: { name: string; title: string; line: string }[] = [
  {
    name: 'seconds_late',
    title: 'Seconds late',
    line: 'How many seconds after the due time it came in',
  },
  {
    name: 'seconds',
    title: 'Seconds since the start',
    line: 'How many seconds after the contest started it came in',
  },
  {
    name: 'compiled',
    title: 'Whether it compiled',
    line: '1 when it compiled, else 0',
  },
];

export type Column = {
  name: string;
  title: string | null;
  unit: string | null;
  kind: 'number' | 'text';
};

/** What a workflow's `outputs` gives a run, each a column of it. */
export function outputColumns(file: unknown, textValues: readonly string[]): Column[] {
  if (!isRecord(file) || !isRecord(file.outputs)) return [];
  return Object.entries(file.outputs).map(([name, entry]) => ({
    name,
    title: isRecord(entry) && textOf(entry.title) !== '' ? textOf(entry.title) : null,
    unit: isRecord(entry) && textOf(entry.unit) !== '' ? textOf(entry.unit) : null,
    kind: textValues.includes(name) ? ('text' as const) : ('number' as const),
  }));
}

/**
 * Each input set for each run, the task's or the contestant's in parts, as a
 * column of every run, as the server's binder makes it: a number input a
 * number, a text input text. An input of another type is a column no
 * formula reads, so it is left out; one whose type is not known yet is
 * taken as a number.
 */
export function runInputColumns(
  columns: readonly string[],
  inputs: readonly { id: string; type: string | null }[],
): Column[] {
  return columns.flatMap((name): Column[] => {
    const type = inputs.find((input) => input.id === name)?.type ?? null;
    if (type !== null && type !== 'number' && type !== 'text') return [];
    return [
      { name, title: null, unit: null, kind: type === 'text' ? 'text' : 'number' },
    ];
  });
}

/**
 * What a value may read, as the editor colours it and offers it: the
 * values, the facts, the groups and each column of their runs. `kinds` is
 * what each value gives, as the server last said: one giving text or a run
 * is coloured so.
 */
export function scopeOf(
  groups: ScoreGroup[],
  values: ScoreValue[],
  columns: Column[],
  kinds: Readonly<Record<string, string>>,
): FormulaScope {
  const sets = [
    ...groups.map((group) => group.name).filter((name) => name !== ''),
    'all',
  ];
  const named = values.map((value) => value.name).filter((name) => name !== '');
  const columnTexts = columns
    .filter((column) => column.kind === 'text')
    .map((column) => column.name);
  return {
    where: 'task',
    names: [...named, ...FACTS.map((fact) => fact.name)],
    sets,
    each: sets.flatMap((set) => columns.map((column) => `${set}.${column.name}`)),
    texts: [
      ...sets.flatMap((set) => columnTexts.map((column) => `${set}.${column}`)),
      ...named.filter((name) => kinds[name] === 'text'),
    ],
    picks: named.filter((name) => kinds[name] === 'run'),
    fields: Object.fromEntries(columns.map((column) => [column.name, column.kind])),
    about: {
      ...Object.fromEntries(FACTS.map((fact) => [fact.name, `A fact: ${fact.line}`])),
      ...Object.fromEntries(
        sets.map((set) => [set, set === 'all' ? 'Every run' : 'A group']),
      ),
      ...Object.fromEntries(
        sets.flatMap((set) =>
          columns.map((column) => [
            `${set}.${column.name}`,
            `For each run in ${set}: ${column.title ?? column.name}`,
          ]),
        ),
      ),
    },
  };
}
