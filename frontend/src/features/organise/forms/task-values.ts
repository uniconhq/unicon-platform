import type { DeclaredInput } from '@/api/types';
import {
  isRecord,
  namedTwice,
  numberValue,
  scalarOf,
  textAt,
  textOf,
  writeAt,
  type Values,
} from './values';
import type { Catalogue } from '../formula/catalogue';
import { textValues } from '../formula/gives';
import {
  freshKey,
  inParts,
  testColumns,
  readScoring,
  writeScoring,
  type CheckDraft,
  type ScoreGroup,
  type ScoreValue,
  type Show,
} from '../task/scoring-model';

/**
 * The task's request as the form's fields. Every field is text, so an empty
 * one is "not set". The form writes only what changed from what it read.
 *
 * The workflow's declarations, when they can be read, say which inputs there
 * are and each one's type, so a value is written as its type. Who gives each
 * is the task's: the entrant, by `entrant` and its form details; one value
 * per run, by a column of `runs`; or the task, by a value. When the
 * declarations cannot be read, the cards show no input to edit.
 */
export type TaskValues = {
  name: string;
  workflow: string;
  inputs: InputValues[];
  /** `runs`: the inputs that change from run to run, and one row per run. */
  runs: RunsValues;
  /** Groups of runs, by the repeated inputs they pick. */
  scoreGroups: ScoreGroup[];
  /** Named results, each a formula. */
  scoreValues: ScoreValue[];
  /** What entrants are shown of the result, and when. */
  show: Show;
  checks: CheckDraft[];
  /** `environment`: each language's toolchain and packages. */
  toolchains: ToolchainValues[];
  max: string;
  rateCount: string;
  ratePer: string;
};

/** One language of `environment`, its lists one entry a line. */
export type ToolchainValues = {
  key: string;
  language: string;
  version: string;
  conda: string;
  packages: string;
};

/** Who fills an input: the organiser, the entrant, or one value per run. */
export type Give = 'setting' | 'entrant' | 'per-run';

export type RunsValues = {
  inputs: string[];
  rows: RunValues[];
};

/** One run: a value for each input, an entrant's input by its part's number. */
export type RunValues = { cells: Record<string, string> };

/** One part of an entrant's input given in parts, as its form shows it. */
export type PartValues = { title: string; maxSize: string };

export type InputValues = {
  id: string;
  /** Whether the entry was in the request as read. */
  read: boolean;
  kind: 'details' | 'value';
  /**
   * How the request holds the entry: form details or a value. It differs from
   * `kind` when the workflow declares the input the other way, and a save
   * then writes the entry afresh as `kind`.
   */
  shape: 'details' | 'value';
  /** The type the workflow declares for the input, or null when it is not known. */
  type: string | null;
  label: string;
  /** The enum's options the contestant picks from, comma-separated. */
  options: string;
  default: string;
  min: string;
  max: string;
  maxSize: string;
  /** An entrant's input given in parts, one for each run that names it. */
  parts: PartValues[];
  value: string;
  /** The value names a secret of the org rather than being the value. */
  secret: boolean;
  /**
   * Who fills it: the entrant, one value per run, or the organiser. Absent
   * on a setting, which the organiser fills.
   */
  give?: Give;
};

export function emptyInput(
  id: string,
  kind: InputValues['kind'],
  type: string | null = null,
): InputValues {
  return {
    id,
    read: false,
    kind,
    shape: kind,
    type,
    label: '',
    options: '',
    default: '',
    min: '',
    max: '',
    maxSize: '',
    parts: [],
    value: '',
    secret: false,
  };
}

/** One new run, every cell not set but those of `parted`, which name part 1. */
export function emptyRow(
  inputs: readonly string[],
  parted: readonly string[] = [],
): RunValues {
  return {
    cells: Object.fromEntries(inputs.map((id) => [id, parted.includes(id) ? '1' : ''])),
  };
}

/** `runs` with the column `id` added, every row given `value`. */
export function withColumn(runs: RunsValues, id: string, value = ''): RunsValues {
  return {
    inputs: [...runs.inputs, id],
    rows:
      runs.rows.length === 0
        ? [{ cells: { [id]: value } }]
        : runs.rows.map((row) => ({ cells: { ...row.cells, [id]: value } })),
  };
}

/** `runs` without the column `id`, in its inputs and in every row. */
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
export function withoutPart(runs: RunsValues, id: string, number: number): RunsValues {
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
export function groupsWithoutPart(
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
    return id in group.picks ? { ...group, picks } : group;
  });
}

/**
 * Checks once part `removed` of `id` is gone, its value out of each list;
 * with none removed, the input is given once, so the lists go.
 */
export function checksWithoutPart(
  checks: CheckDraft[],
  id: string,
  removed?: number,
): CheckDraft[] {
  return checks.map((check) => {
    const given = check.submit[id];
    if (!Array.isArray(given)) return check;
    const submit = { ...check.submit };
    if (removed === undefined) delete submit[id];
    else submit[id] = given.filter((_, index) => index !== removed - 1);
    return { ...check, submit };
  });
}

/** Whether the request holds an input the other way from how the workflow declares it. */
export function heldTheOtherWay(input: InputValues): boolean {
  return input.read && input.shape !== input.kind;
}

/**
 * An entry as the form shows it, typed as its declaration says. An entry
 * that is not the entrant's is a value the task gives: one held as form
 * details reads as empty, and the save writes the entry afresh.
 */
function readInput(id: string, entry: unknown, declared?: DeclaredInput): InputValues {
  const read = readEntry(id, entry);
  if (declared === undefined) return read;
  const typed = { ...read, type: declared.type };
  if (read.give === 'entrant' || read.shape === 'value') return typed;
  return { ...emptyInput(id, 'value', declared.type), read: true, shape: read.shape };
}

function readEntry(id: string, entry: unknown): InputValues {
  const input = { ...emptyInput(id, 'value'), read: true };
  if (entry === 'entrant')
    return { ...input, kind: 'details', shape: 'details', give: 'entrant' };
  if (isRecord(entry) && Object.hasOwn(entry, 'entrant')) {
    const details = entry['entrant'];
    const from = isRecord(details) ? readEntry(id, details) : input;
    return { ...from, kind: 'details', shape: 'details', give: 'entrant', read: true };
  }
  if (isRecord(entry) && !Object.hasOwn(entry, 'secret')) {
    const options = entry['options'];
    return {
      ...input,
      kind: 'details',
      shape: 'details',
      parts: listAt(entry, 'parts').map((part) => ({
        title: isRecord(part) ? textOf(part['title']) : '',
        maxSize: isRecord(part) ? textOf(part['max_size']) : '',
      })),
      label: textOf(entry['label']),
      options: Array.isArray(options)
        ? options.map(textOf).join(', ')
        : textOf(options),
      default: textOf(entry['default']),
      min: textOf(entry['min']),
      max: textOf(entry['max']),
      maxSize: textOf(entry['max_size']),
    };
  }
  if (isRecord(entry))
    return { ...input, secret: true, value: textOf(entry['secret']) };
  return { ...input, value: textOf(entry) };
}

/** `runs` as one table, its columns every input a run gives, in order. */
function readRuns(node: unknown): RunsValues {
  const rows = Array.isArray(node) ? node.filter(isRecord) : [];
  const inputs = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return {
    inputs,
    rows: rows.map((row) => ({
      cells: Object.fromEntries(inputs.map((id) => [id, textOf(row[id])])),
    })),
  };
}

const listAt = (node: Record<string, unknown>, key: string): unknown[] => {
  const found = node[key];
  return Array.isArray(found) ? found : [];
};

const lines = (node: unknown) =>
  Array.isArray(node) ? node.map(textOf).join('\n') : '';

/** `environment` as rows. */
function readToolchains(node: unknown): ToolchainValues[] {
  if (!isRecord(node)) return [];
  return Object.entries(node).map(([language, entry]) => {
    const given = isRecord(entry) ? entry : {};
    return {
      key: freshKey('t'),
      language,
      version: textOf(given['version']),
      conda: lines(given['conda']),
      packages: lines(given['packages']),
    };
  });
}

/** `declared` are the inputs the workflow declares, when they could be read. */
export function readTask(
  values: Values,
  declared: DeclaredInput[] | null = null,
): TaskValues {
  const at = (...path: string[]) => textAt(values, path);
  const runs = readRuns(values['runs']);
  const inputs = values['inputs'];

  const given = isRecord(inputs)
    ? Object.entries(inputs).map(([id, entry]) =>
        readInput(
          id,
          entry,
          declared?.find((input) => input.id === id),
        ),
      )
    : [];
  // Every input the workflow declares has its fields, the ones the request
  // leaves out empty, so each is filled in where it is shown.
  const missing = (declared ?? [])
    .filter((input) => !given.some((found) => found.id === input.id))
    .map((input) => emptyInput(input.id, 'value', input.type));
  // A column the entrant does not give is the task's, a value per run.
  const withGive = [...given, ...missing].map((input) =>
    runs.inputs.includes(input.id) && input.give !== 'entrant'
      ? { ...input, give: 'per-run' as const }
      : input,
  );
  const scoring = readScoring(values);

  return {
    name: at('name'),
    workflow: at('workflow'),
    inputs: withGive,
    runs,
    scoreGroups: scoring.scoreGroups,
    scoreValues: scoring.scoreValues,
    show: scoring.show,
    checks: scoring.checks,
    toolchains: readToolchains(values['environment']),
    max: at('submissions', 'max'),
    rateCount: at('submissions', 'rate', 'count'),
    ratePer: at('submissions', 'rate', 'per'),
  };
}

const text = (value: string) => (value.trim() === '' ? undefined : value);
const optionsOf = (value: string) => {
  const options = value
    .split(',')
    .map((option) => option.trim())
    .filter((option) => option !== '');
  return options.length === 0 ? undefined : options;
};

const listOf = (value: string) => {
  const entries = value
    .split('\n')
    .map((entry) => entry.trim())
    .filter((entry) => entry !== '');
  return entries.length === 0 ? undefined : entries;
};

/** What keeps a save back: two rows for one language, which the request holds once. */
export function toolchainProblems(toolchains: readonly ToolchainValues[]): string[] {
  return namedTwice(
    toolchains.map((row) => row.language.trim()),
    (language) => `Two toolchains are for “${language}”. Keep one.`,
    'Two toolchains have no language.',
  );
}

/** `environment` as the request holds it, or none when no language is named. */
function environmentOf(
  toolchains: ToolchainValues[],
): Record<string, unknown> | undefined {
  if (toolchains.length === 0) return undefined;
  return Object.fromEntries(
    toolchains.map((row) => {
      const entry: Record<string, unknown> = {};
      const version = text(row.version.trim());
      const conda = listOf(row.conda);
      const packages = listOf(row.packages);
      if (version !== undefined) entry.version = version;
      if (conda !== undefined) entry.conda = conda;
      if (packages !== undefined) entry.packages = packages;
      return [row.language.trim(), entry];
    }),
  );
}

/**
 * A value typed into a field as its declared type: a number, true or false,
 * or text as it is (an enum's option, a path, a sentence), even when it reads
 * as a number. With no type known, whatever it reads as. Empty is no value.
 */
function typedValue(type: string | null, text: string): unknown {
  if (text.trim() === '') return undefined;
  switch (type) {
    case 'number':
      return numberValue(text);
    case 'boolean':
      return text.trim() === 'true' ? true : text.trim() === 'false' ? false : text;
    case 'text':
    case 'enum':
    case 'file':
    case 'folder':
      return text;
    default:
      return scalarOf(text);
  }
}

/**
 * An input entry as the request holds it, for one added or turned the other way.
 * A value left empty is no entry, so the save names the input as missing
 * rather than as the wrong type.
 */
function inputEntry(input: InputValues): unknown {
  if (input.kind === 'value') {
    if (input.secret)
      return input.value.trim() === '' ? undefined : { secret: input.value };
    return typedValue(input.type, input.value);
  }
  const details: Record<string, unknown> = {};
  const add = (key: string, value: unknown) => {
    if (value !== undefined) details[key] = value;
  };
  add('label', text(input.label));
  add('options', optionsOf(input.options));
  add('default', typedValue(input.type, input.default));
  add('min', numberValue(input.min));
  add('max', numberValue(input.max));
  add('max_size', text(input.maxSize));
  return details;
}

/** An entrant's parts as the request holds them, or none while not given in parts. */
function partsOf(parts: PartValues[]): unknown[] | undefined {
  if (parts.length === 0) return undefined;
  return parts.map((part) => {
    const entry: Record<string, unknown> = {};
    const title = text(part.title.trim());
    const size = text(part.maxSize.trim());
    if (title !== undefined) entry.title = title;
    if (size !== undefined) entry.max_size = size;
    return entry;
  });
}

/** An entrant's input: `entrant` alone, or `{entrant: {label, ...}}` with its form. */
function entrantEntry(input: InputValues): unknown {
  const details = inputEntry({ ...input, kind: 'details' });
  const parts = partsOf(input.parts);
  if (!isRecord(details)) return 'entrant';
  if (parts !== undefined) details.parts = parts;
  if (Object.keys(details).length === 0) return 'entrant';
  return { entrant: details };
}

/** The type a run's cell is written as: an entrant's names its part by number. */
function cellType(inputs: readonly InputValues[], id: string): string | null {
  if (inParts(inputs).some((input) => input.id === id)) return 'number';
  return inputs.find((item) => item.id === id)?.type ?? null;
}

/** Whether an entry holds nothing to write: no value, or no form detail. */
function emptyEntry(input: InputValues): boolean {
  const entry = inputEntry(input);
  return entry === undefined || (isRecord(entry) && Object.keys(entry).length === 0);
}

/** `runs` as the request holds it, each row a map of input to value. */
function runsWritten(runs: RunsValues, inputs: InputValues[]): unknown[] {
  if (runs.inputs.length === 0) return [];
  return runs.rows.map((row) =>
    Object.fromEntries(
      runs.inputs.map((id) => [
        id,
        typedValue(cellType(inputs, id), row.cells[id] ?? ''),
      ]),
    ),
  );
}

/**
 * The task's values that give text, as the forge reads them: a run's text
 * columns are `verdict` and each text input set for each run.
 */
function givingText(values: TaskValues, catalogue: Catalogue): Set<string> {
  const trees = Object.fromEntries(
    values.scoreValues
      .filter((value) => value.name.trim() !== '' && value.tree !== null)
      .map((value) => [value.name.trim(), value.tree]),
  );
  const texts = testColumns(values.runs.inputs, values.inputs)
    .filter((column) => column.kind === 'text')
    .map((column) => column.name);
  return textValues(trees, new Set(['verdict', ...texts]), catalogue);
}

/**
 * Write what changed between `before` and `after` into the values. A
 * manager's save leaves the admin's keys alone; the form holds them still too.
 */
export function writeTask(
  values: Values,
  before: TaskValues,
  after: TaskValues,
  {
    admin,
    catalogue = null,
  }: {
    admin: boolean;
    /** The blocks, which tell a value that gives text; none while not loaded. */
    catalogue?: Catalogue | null;
  },
): void {
  const put = (
    path: string[],
    from: string,
    to: string,
    as: (value: string) => unknown,
    prune = false,
  ) => {
    if (from !== to) writeAt(values, path, as(to), { prune });
  };

  if (admin) {
    put(['name'], before.name, after.name, (value) => value);
    put(['submissions', 'max'], before.max, after.max, numberValue, true);
    put(
      ['submissions', 'rate', 'count'],
      before.rateCount,
      after.rateCount,
      numberValue,
      true,
    );
    put(
      ['submissions', 'rate', 'per'],
      before.ratePer,
      after.ratePer,
      numberValue,
      true,
    );
  }
  put(['workflow'], before.workflow, after.workflow, text);

  for (const input of before.inputs) {
    if (!after.inputs.some((kept) => kept.id === input.id)) {
      writeAt(values, ['inputs', input.id], undefined, { prune: true });
    }
  }
  for (const input of after.inputs) {
    const was = before.inputs.find((old) => old.id === input.id);
    const path = (key?: string) =>
      key === undefined ? ['inputs', input.id] : ['inputs', input.id, key];
    if (input.give === 'per-run') {
      writeAt(values, path(), undefined, { prune: true });
      continue;
    }
    if (input.give === 'entrant') {
      if (
        was === undefined ||
        was.give !== 'entrant' ||
        JSON.stringify(entrantEntry(was)) !== JSON.stringify(entrantEntry(input))
      ) {
        writeAt(values, path(), entrantEntry(input), { prune: true });
      }
      continue;
    }
    if (was === undefined && emptyEntry(input)) continue;
    if (was === undefined || was.shape !== input.kind) {
      writeAt(values, path(), inputEntry(input), { prune: true });
    } else if (input.kind === 'value') {
      if (was.value !== input.value || was.secret !== input.secret) {
        writeAt(values, path(), inputEntry(input), { prune: true });
      }
    } else {
      // An entrant's input left with no detail goes from the settings, as
      // one never given details is never written.
      put(path('label'), was.label, input.label, text, true);
      put(path('options'), was.options, input.options, optionsOf, true);
      put(
        path('default'),
        was.default,
        input.default,
        (value) => typedValue(input.type, value),
        true,
      );
      put(path('min'), was.min, input.min, numberValue, true);
      put(path('max'), was.max, input.max, numberValue, true);
      put(path('max_size'), was.maxSize, input.maxSize, text, true);
    }
  }

  if (JSON.stringify(before.runs) !== JSON.stringify(after.runs)) {
    const written = runsWritten(after.runs, after.inputs);
    writeAt(values, ['runs'], written.length === 0 ? undefined : written, {
      prune: true,
    });
  }

  if (
    JSON.stringify(environmentOf(before.toolchains)) !==
    JSON.stringify(environmentOf(after.toolchains))
  ) {
    writeAt(values, ['environment'], environmentOf(after.toolchains), { prune: true });
  }

  writeScoring(
    values,
    before,
    after,
    (value) => value.tree,
    (input, text, pick) =>
      typedValue(
        pick === true
          ? cellType(after.inputs, input)
          : (after.inputs.find((item) => item.id === input)?.type ?? null),
        text,
      ),
    catalogue === null ? new Set() : givingText(after, catalogue),
  );
}
