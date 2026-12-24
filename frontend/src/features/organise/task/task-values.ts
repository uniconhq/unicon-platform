import type { DeclaredInput } from '@/api/schema';
import {
  isRecord,
  numberValue,
  optionsOf,
  scalarOf,
  textAt,
  textOf,
  writeAt,
  type Values,
} from '../shared/values';
import {
  readScoring,
  writeScoring,
  type CheckDraft,
  type ScoreValue,
  type StoredLines,
} from './scoring/scoring-values';
import {
  environmentOf,
  readToolchains,
  type ToolchainValues,
} from '../shared/toolchain-values';
import { inParts } from './input-parts';
import type { Show } from './scoring/show';
import type { ScoreGroup } from './scoring/groups';

/**
 * The task's request as the form's fields. Every field is text, so an empty
 * one is "not set". The form writes only what changed from what it read.
 * The workflow's declarations, when they can be read, give each input's type.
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
  /** What contestants are shown of the result, and when. */
  show: Show;
  checks: CheckDraft[];
  /** `environment`: each language's toolchain and packages. */
  toolchains: ToolchainValues[];
  max: string;
  rateCount: string;
  ratePer: string;
  /** What the task's machines have at least: cores, and disk in GB. */
  cores: string;
  disk: string;
};

/** Who fills an input: the organiser, the contestant, or one value per run. */
export type Give = 'setting' | 'contestant' | 'per-run';

export type RunsValues = {
  inputs: string[];
  rows: RunValues[];
};

/** One run: a value for each input, a contestant's input by its part's number.
 * */
export type RunValues = { cells: Record<string, string> };

/** One part of a contestant's input given in parts, as its form shows it. */
export type PartValues = { title: string; maxSize: string };

export type InputValues = {
  id: string;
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
  /** A contestant's input given in parts, one for each run that names it. */
  parts: PartValues[];
  value: string;
  /**
   * Who fills it: the contestant, one value per run, or the organiser. Absent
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
  };
}

/**
 * An entry as the form shows it, typed as its declaration says. An entry
 * that is not the contestant's is a value the task gives: one held as form
 * details reads as empty, and the save writes the entry afresh.
 */
function readInput(id: string, entry: unknown, declared?: DeclaredInput): InputValues {
  const read = readEntry(id, entry);
  return declared === undefined ? read : typedAs(read, declared.type);
}

/** `input` as a workflow declaring it a `type` asks for it. */
export function typedAs(input: InputValues, type: string): InputValues {
  if (input.give === 'contestant' || input.kind === 'value') return { ...input, type };
  return { ...emptyInput(input.id, 'value', type), shape: input.shape };
}

function readEntry(id: string, entry: unknown): InputValues {
  const input = emptyInput(id, 'value');
  if (entry === 'contestant')
    return { ...input, kind: 'details', shape: 'details', give: 'contestant' };
  if (isRecord(entry) && Object.hasOwn(entry, 'contestant')) {
    const details = entry['contestant'];
    const from = isRecord(details) ? readEntry(id, details) : input;
    return { ...from, kind: 'details', shape: 'details', give: 'contestant' };
  }
  if (isRecord(entry)) {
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
  return { ...input, value: textOf(entry) };
}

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

/** `declared` are the inputs the workflow declares, when they could be read. */
export function readTask(
  values: Values,
  declared: DeclaredInput[] | null = null,
  /** Each stored value's line, as the server prints it, by name. */
  formulas: StoredLines = {},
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
  const withGive = [...given, ...missing].map((input) =>
    runs.inputs.includes(input.id) && input.give !== 'contestant'
      ? { ...input, give: 'per-run' as const }
      : input,
  );
  const scoring = readScoring(values, formulas);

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
    cores: at('cores'),
    disk: at('disk'),
  };
}

const text = (value: string) => (value.trim() === '' ? undefined : value);

const options = (value: string) => {
  const chosen = optionsOf(value);
  return chosen.length === 0 ? undefined : chosen;
};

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
    case null:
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
  if (input.kind === 'value') return typedValue(input.type, input.value);
  const details: Record<string, unknown> = {};
  const add = (key: string, value: unknown) => {
    if (value !== undefined) details[key] = value;
  };
  add('label', text(input.label));
  add('options', options(input.options));
  add('default', typedValue(input.type, input.default));
  add('min', numberValue(input.min));
  add('max', numberValue(input.max));
  add('max_size', text(input.maxSize));
  return details;
}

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

/** A contestant's input: `contestant` alone, or `{contestant: {label, ...}}` with its
 * form. */
function contestantEntry(input: InputValues): unknown {
  const details = inputEntry({ ...input, kind: 'details' });
  const parts = partsOf(input.parts);
  if (!isRecord(details)) return 'contestant';
  if (parts !== undefined) details.parts = parts;
  if (Object.keys(details).length === 0) return 'contestant';
  return { contestant: details };
}

/** The type a run's cell is written as: a contestant's names its part by number. */
function cellType(inputs: readonly InputValues[], id: string): string | null {
  if (inParts(inputs).some((input) => input.id === id)) return 'number';
  return inputs.find((item) => item.id === id)?.type ?? null;
}

function emptyEntry(input: InputValues): boolean {
  const entry = inputEntry(input);
  return entry === undefined || (isRecord(entry) && Object.keys(entry).length === 0);
}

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
 * Each input set for each run with the values its runs take, as the request
 * writes them, which a fold's `weights` name.
 */
export function runKeys(values: TaskValues): Record<string, unknown[]> {
  const rows = runsWritten(values.runs, values.inputs) as Record<string, unknown>[];
  return Object.fromEntries(
    values.runs.inputs.map((id) => [
      id,
      [...new Set(rows.map((row) => row[id]).filter((each) => each !== undefined))],
    ]),
  );
}

function putChange(
  values: Values,
  path: string[],
  from: string,
  to: string,
  as: (value: string) => unknown,
  prune = false,
): void {
  if (from !== to) writeAt(values, path, as(to), { prune });
}

/** Writes what changed of one input, `was` before; undefined for one just shown. */
function writeInput(
  values: Values,
  was: InputValues | undefined,
  input: InputValues,
): void {
  const at = ['inputs', input.id];
  const whole = (entry: unknown) => writeAt(values, at, entry, { prune: true });
  if (input.give === 'per-run') {
    whole(undefined);
    return;
  }
  if (input.give === 'contestant') {
    const entry = contestantEntry(input);
    if (
      was?.give !== 'contestant' ||
      JSON.stringify(contestantEntry(was)) !== JSON.stringify(entry)
    )
      whole(entry);
    return;
  }
  if (was === undefined) {
    if (!emptyEntry(input)) whole(inputEntry(input));
    return;
  }
  if (was.shape !== input.kind) {
    whole(inputEntry(input));
    return;
  }
  if (input.kind === 'value') {
    if (was.value !== input.value) whole(inputEntry(input));
    return;
  }
  // A contestant's input left with no detail goes from the settings, as one
  // never given details is never written.
  const put = (key: string, of: InputText, as: (value: string) => unknown) =>
    putChange(values, [...at, key], was[of], input[of], as, true);
  put('label', 'label', text);
  put('options', 'options', options);
  put('default', 'default', (value) => typedValue(input.type, value));
  put('min', 'min', numberValue);
  put('max', 'max', numberValue);
  put('max_size', 'maxSize', text);
}

type InputText = 'label' | 'options' | 'default' | 'min' | 'max' | 'maxSize';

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
    texts = new Set(),
  }: {
    admin: boolean;
    /** The values that give text, as the server says, whose expected value a check writes as text. */
    texts?: ReadonlySet<string>;
  },
): void {
  if (admin) {
    putChange(values, ['name'], before.name, after.name, (value) => value);
    putChange(values, ['submissions', 'max'], before.max, after.max, numberValue, true);
    putChange(
      values,
      ['submissions', 'rate', 'count'],
      before.rateCount,
      after.rateCount,
      numberValue,
      true,
    );
    putChange(
      values,
      ['submissions', 'rate', 'per'],
      before.ratePer,
      after.ratePer,
      numberValue,
      true,
    );
  }
  putChange(values, ['workflow'], before.workflow, after.workflow, text);
  putChange(values, ['cores'], before.cores, after.cores, numberValue, true);
  putChange(values, ['disk'], before.disk, after.disk, numberValue, true);

  for (const input of before.inputs) {
    if (!after.inputs.some((kept) => kept.id === input.id)) {
      writeAt(values, ['inputs', input.id], undefined, { prune: true });
    }
  }
  for (const input of after.inputs)
    writeInput(
      values,
      before.inputs.find((old) => old.id === input.id),
      input,
    );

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
    (input, text, pick) =>
      typedValue(
        pick === true
          ? cellType(after.inputs, input)
          : (after.inputs.find((item) => item.id === input)?.type ?? null),
        text,
      ),
    texts,
  );
}
