import type { DefinitionError } from '@/api/schema';
import { isRecord, textOf } from '../../shared/values';

/**
 * A moment contestants see a part of the result at: `always`, as soon as a
 * grading ends, and for inputs whenever the statement is; `after_deadline`,
 * once the task has closed for everyone; `after_release`, while its results
 * are released. The two later ones are separate: either may come first.
 */
export type Moment = 'always' | 'after_deadline' | 'after_release';

export const MOMENTS: { value: Moment; label: string }[] = [
  { value: 'always', label: 'Always' },
  { value: 'after_deadline', label: 'After the deadline' },
  { value: 'after_release', label: 'After release' },
];

/** What `show` names by itself at a moment: values, the task's settings, and outputs given once. */
export type ShowKind = 'values' | 'inputs' | 'outputs';

const KINDS: ShowKind[] = ['values', 'inputs', 'outputs'];

/** One entry of a moment's `runs`: the runs `of` picks, and the fields shown of each. */
type ShownRuns = { of: string; fields: string[] };

type Shown = Record<ShowKind, string[]> & { runs: ShownRuns[] };

/** Nothing is shown unless named. */
export type Show = Record<Moment, Shown>;

const nothingShown = (): Shown => ({ values: [], inputs: [], outputs: [], runs: [] });

export function emptyShow(): Show {
  return {
    always: nothingShown(),
    after_deadline: nothingShown(),
    after_release: nothingShown(),
  };
}

function names(node: unknown): string[] {
  if (!Array.isArray(node)) return [];
  return node.map(textOf).filter((name) => name !== '');
}

export function readShow(node: unknown): Show {
  const show = emptyShow();
  if (!isRecord(node)) return show;
  for (const { value: moment } of MOMENTS) {
    const listed = node[moment];
    if (!isRecord(listed)) continue;
    for (const kind of KINDS) show[moment][kind] = names(listed[kind]);
    show[moment].runs = (Array.isArray(listed.runs) ? listed.runs : []).flatMap(
      (entry): ShownRuns[] =>
        isRecord(entry) && textOf(entry.of) !== ''
          ? [{ of: textOf(entry.of), fields: names(entry.fields) }]
          : [],
    );
  }
  return show;
}

/**
 * `show` as the request writes it: each moment with something listed, each
 * list in its order and only when it names something, a run entry only
 * with a field; none at all when nothing is shown.
 */
export function showLists(show: Show): Record<string, unknown> | undefined {
  const written: Record<string, unknown> = {};
  for (const { value: moment } of MOMENTS) {
    const listed: Record<string, unknown> = {};
    for (const kind of KINDS) {
      const named = show[moment][kind].filter((name) => name.trim() !== '');
      if (named.length > 0) listed[kind] = named;
    }
    const runs = show[moment].runs.filter((entry) => entry.fields.length > 0);
    if (runs.length > 0) listed.runs = runs.map(({ of, fields }) => ({ of, fields }));
    if (Object.keys(listed).length > 0) written[moment] = listed;
  }
  return Object.keys(written).length === 0 ? undefined : written;
}

export function momentsOf(show: Show, kind: ShowKind, name: string): Moment[] {
  return MOMENTS.map(({ value }) => value).filter((moment) =>
    show[moment][kind].includes(name),
  );
}

export function runMoments(show: Show, of: string, field: string): Moment[] {
  return MOMENTS.map(({ value }) => value).filter((moment) =>
    show[moment].runs.some((entry) => entry.of === of && entry.fields.includes(field)),
  );
}

/** A name has one moment, so turning one on takes it out of the others. */
export function withMoment(
  show: Show,
  kind: ShowKind,
  name: string,
  moment: Moment,
  on: boolean,
): Show {
  const next = structuredClone(show);
  for (const { value: at } of MOMENTS) {
    const list = next[at][kind];
    if (at === moment && on) {
      if (!list.includes(name)) next[at][kind] = [...list, name];
    } else if (at === moment || on) {
      next[at][kind] = list.filter((each) => each !== name);
    }
  }
  return next;
}

export function withRunMoment(
  show: Show,
  of: string,
  field: string,
  moment: Moment,
  on: boolean,
): Show {
  const next = structuredClone(show);
  const set = (at: Moment, shown: boolean) => {
    const runs = next[at].runs;
    const entry = runs.find((each) => each.of === of);
    if (shown && entry === undefined) runs.push({ of, fields: [field] });
    else if (shown && entry !== undefined && !entry.fields.includes(field))
      entry.fields.push(field);
    else if (!shown && entry !== undefined) {
      entry.fields = entry.fields.filter((each) => each !== field);
      if (entry.fields.length === 0)
        next[at].runs = runs.filter((each) => each !== entry);
    }
  };
  for (const { value: at } of MOMENTS) {
    if (at === moment) set(at, on);
    else if (on) set(at, false);
  }
  return next;
}

export function renamedInShow(
  show: Show,
  kind: ShowKind | 'runs',
  from: string,
  to: string,
): Show {
  if (from === to) return show;
  const next = structuredClone(show);
  for (const { value: moment } of MOMENTS) {
    if (kind === 'runs') {
      for (const entry of next[moment].runs) if (entry.of === from) entry.of = to;
    } else {
      next[moment][kind] = next[moment][kind].map((name) =>
        name === from ? to : name,
      );
    }
  }
  return next;
}

export function withoutInShow(show: Show, kind: ShowKind | 'runs', name: string): Show {
  const next = structuredClone(show);
  for (const { value: moment } of MOMENTS) {
    if (kind === 'runs')
      next[moment].runs = next[moment].runs.filter((e) => e.of !== name);
    else next[moment][kind] = next[moment][kind].filter((each) => each !== name);
  }
  return next;
}

/** Each run entry's `of`, in the order `show` first lists it. */
export function runEntries(show: Show): string[] {
  return [
    ...new Set(
      MOMENTS.flatMap(({ value }) => show[value].runs.map((entry) => entry.of)),
    ),
  ];
}

/** A row of the show grid: a part by its kind and name, or a run entry's field or its `of`. */
export function showSpot(
  kind: ShowKind | 'runs',
  name: string,
  field?: string,
): string {
  return JSON.stringify(field === undefined ? [kind, name] : [kind, name, field]);
}

/**
 * What the server said of each part `show` names, by its row (`showSpot`):
 * the problems at its place in `show` as the request writes it.
 */
export function showTroublesOf(
  show: Show,
  errors: readonly DefinitionError[],
): Map<string, string> {
  const said = new Map<string, string[]>();
  const add = (spot: string, message: string) => {
    const before = said.get(spot) ?? [];
    if (!before.includes(message)) said.set(spot, [...before, message]);
  };
  for (const error of errors) {
    const [top, second, moment, kind, index, part, place] = error.path;
    if (top !== 'scoring' || second !== 'show' || typeof index !== 'number') continue;
    const shown = MOMENTS.find(({ value }) => value === moment)?.value;
    if (shown === undefined) continue;
    if (kind === 'runs') {
      const entry = show[shown].runs.filter((each) => each.fields.length > 0)[index];
      if (entry === undefined) continue;
      const field = part === 'fields' && typeof place === 'number' ? place : null;
      if (field === null) add(showSpot('runs', entry.of), error.message);
      else {
        const name = entry.fields[field];
        if (name !== undefined) add(showSpot('runs', entry.of, name), error.message);
      }
      continue;
    }
    const listed = KINDS.find((each) => each === kind);
    if (listed === undefined) continue;
    const name = show[shown][listed].filter((each) => each.trim() !== '')[index];
    if (name !== undefined) add(showSpot(listed, name), error.message);
  }
  return new Map([...said].map(([spot, messages]) => [spot, messages.join(' ')]));
}
