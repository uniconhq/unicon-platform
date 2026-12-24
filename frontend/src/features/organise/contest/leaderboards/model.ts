import { stands, type BuiltLine, type FormulaAnswer } from '../../formula/check';
import type { FormulaScope } from '../../formula/pieces';
import { written, type Tree, formulaValue, treeOf } from '../../formula/tree';
import {
  entriesAt,
  isRecord,
  numberOf,
  textOf,
  writeAt,
  valueAt,
  type Named,
  type Values,
} from '../../shared/values';
import { instantOf, isoOf, localOf } from '../../shared/times';

/**
 * A leaderboard as the editor holds it. A
 * column's `text` is its line, the server's for the stored tree until the
 * organiser edits it; `tree` is the tree for the line `built` at the place
 * `at`, which a save writes: the stored one until the line is edited, then
 * the server's for the edited line at its place as it stands.
 */

/** Who a leaderboard is shown to, and which rows they are given. */
export type Who = 'organisers' | 'contestants' | 'everyone';
export type RowsKind = 'all' | 'own' | 'top';

export type ColumnDraft = BuiltLine & {
  /** Stable while the name is typed. */
  key: string;
  name: string;
  /**
   * The name the leaderboard's sort and display still give the column while its
   * name is typed; they follow once the name is done and no other column's.
   */
  moved?: string;
  tree: Tree | null;
};

export type SortDraft = { name: string; way: 'desc' | 'asc' };
export type ShowDraft = { name: string; decimals: string };

export type LeaderboardDraft = {
  id: string;
  key: string;
  title: string;
  saved: boolean;
  who: Who;
  rows: RowsKind;
  /** How many top rows, when `rows` is `top`. */
  top: string;
  columns: ColumnDraft[];
  sort: SortDraft[];
  display: ShowDraft[];
};

export type FreezeDraft = {
  /** The file's freeze could not be shown, so a save leaves it until it is set again. */
  locked: boolean;
  on: boolean;
  /** The organiser's local time, as the time field holds it. */
  from: string;
  untilManager: boolean;
  until: string;
};

export type LeaderboardsAndFreeze = {
  leaderboards: LeaderboardDraft[];
  freeze: FreezeDraft;
};

/** A leaderboard key is a task handle: the save refuses a longer one. */
const KEY_MAX = 24;

let count = 0;

function nextId(prefix: string): string {
  count += 1;
  return `${prefix}-${String(count)}`;
}

const FREEZE_OFF: FreezeDraft = {
  locked: false,
  on: false,
  from: '',
  untilManager: true,
  until: '',
};

/** A column's field, as a refusal names it: one with no name is `<key>.columns.`. */
export function columnField(leaderboardKey: string, column: ColumnDraft): string {
  return `${leaderboardKey}.columns.${column.name}`;
}

const EMPTY = { text: '', tree: null, built: '' } as const;

export function blankColumn(
  taken: readonly string[],
  start = taken.length + 1,
): ColumnDraft {
  let n = start;
  const occupied = new Set(taken.map(written));
  while (occupied.has(`column_${String(n)}`)) n += 1;
  return { key: nextId('column'), name: `column_${String(n)}`, ...EMPTY };
}

/** A new leaderboard: organisers', one column yet to be given a formula, ordered by it. */
export function blankLeaderboard(taken: readonly string[]): LeaderboardDraft {
  const key = keyFromName('', taken);
  return {
    id: nextId('leaderboard'),
    key,
    title: '',
    saved: false,
    who: 'organisers',
    rows: 'all',
    top: '10',
    columns: [{ key: nextId('column'), name: 'points', ...EMPTY }],
    sort: [{ name: 'points', way: 'desc' }],
    display: [{ name: 'points', decimals: '' }],
  };
}

/** A readable key made once while a leaderboard is new. */
export function keyFromName(name: string, taken: readonly string[]): string {
  let base = name
    .toLowerCase()
    .replace(/[\s-]+/g, '_')
    .replace(/[^a-z0-9_]/g, '');
  if (base === '') base = 'leaderboard';
  if (/^[0-9_]/.test(base)) base = `leaderboard_${base}`;
  base = base.slice(0, KEY_MAX);
  const occupied = new Set(taken.map(written));
  let key = base;
  let suffix = 2;
  while (occupied.has(key)) {
    const end = `_${String(suffix)}`;
    key = base.slice(0, KEY_MAX - end.length) + end;
    suffix += 1;
  }
  return key;
}

export function withLeaderboardName(
  leaderboard: LeaderboardDraft,
  title: string,
  taken: readonly string[],
): LeaderboardDraft {
  return {
    ...leaderboard,
    title,
    key: leaderboard.saved
      ? leaderboard.key
      : keyFromName(title, [
          ...taken,
          ...leaderboard.columns.map((column) => column.name),
        ]),
  };
}

export function renameColumn(
  leaderboard: LeaderboardDraft,
  columnKey: string,
  name: string,
): LeaderboardDraft {
  return {
    ...leaderboard,
    columns: leaderboard.columns.map((column) =>
      column.key === columnKey
        ? { ...column, name, moved: column.moved ?? column.name }
        : column,
    ),
  };
}

/**
 * The leaderboard with the sort and display of a renamed column moved to its new
 * name, once the name is done: not while it is empty or another column's, so
 * a name typed through on the way never takes another column's entries.
 */
export function settleColumn(
  leaderboard: LeaderboardDraft,
  columnKey: string,
): LeaderboardDraft {
  const column = leaderboard.columns.find((item) => item.key === columnKey);
  if (column?.moved === undefined) return leaderboard;
  const { moved: from, name: to } = column;
  if (to.trim() === '') return leaderboard;
  if (leaderboard.columns.some((item) => item.key !== columnKey && item.name === to))
    return leaderboard;
  const move = <T extends { name: string }>(item: T): T =>
    item.name === from && from !== '' ? { ...item, name: to } : item;
  return {
    ...leaderboard,
    columns: leaderboard.columns.map((item) =>
      item.key === columnKey
        ? {
            key: item.key,
            name: to,
            text: item.text,
            tree: item.tree,
            built: item.built,
            at: item.at,
          }
        : item,
    ),
    sort: leaderboard.sort.map(move),
    display: leaderboard.display.map(move),
  };
}

export function dropColumn(
  leaderboard: LeaderboardDraft,
  columnKey: string,
): LeaderboardDraft {
  const column = leaderboard.columns.find((item) => item.key === columnKey);
  const name = column?.moved ?? column?.name ?? '';
  return {
    ...leaderboard,
    columns: leaderboard.columns.filter((item) => item.key !== columnKey),
    sort:
      name === ''
        ? leaderboard.sort
        : leaderboard.sort.filter((item) => item.name !== name),
    display:
      name === ''
        ? leaderboard.display
        : leaderboard.display.filter((item) => item.name !== name),
  };
}

export function setWho(leaderboard: LeaderboardDraft, who: Who): LeaderboardDraft {
  return {
    ...leaderboard,
    who,
    rows: who === 'everyone' && leaderboard.rows === 'own' ? 'all' : leaderboard.rows,
  };
}

export function audienceSentence(who: Who, rows: RowsKind, top: string): string {
  if (who === 'organisers')
    return 'Only organisers see this leaderboard, every row of it.';
  if (who === 'contestants') {
    if (rows === 'own')
      return 'Each contestant sees only their own row, with no place. Organisers always see every row, ranked.';
    if (rows === 'top')
      return `Contestants see the top ${top} rows, and their own row when it is lower. Organisers always see every row.`;
    return 'Contestants see every row, ranked. Organisers always see every row.';
  }
  if (rows === 'top')
    return `Everyone who can see the contest sees the top ${top} rows; a signed-in contestant also sees their own row when it is lower. Organisers always see every row.`;
  return 'Everyone who can see the contest sees every row, ranked. Organisers always see every row.';
}

function readWho(value: unknown): Who {
  return value === 'contestants' || value === 'everyone' || value === 'organisers'
    ? value
    : 'organisers';
}

function readRows(value: unknown): { rows: RowsKind; top: string } {
  if (value === 'own') return { rows: 'own', top: '10' };
  const text = textOf(value);
  if (/^[1-9]\d*$/.test(text)) return { rows: 'top', top: text };
  return { rows: 'all', top: '10' };
}

function readColumns(
  columns: Named[],
  lines: Readonly<Record<string, string>>,
): ColumnDraft[] {
  return columns.map((column) => {
    const name = textOf(column['name']);
    const text = lines[name] ?? '';
    return {
      key: nextId('column'),
      name,
      text,
      tree: treeOf(column['formula']),
      built: text,
    };
  });
}

function readSort(value: unknown): SortDraft[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (!isRecord(item)) return [];
    const entries = Object.entries(item);
    const first = entries[0];
    if (entries.length !== 1 || first === undefined) return [];
    const [name, way] = first;
    return way === 'desc' || way === 'asc' ? [{ name, way }] : [];
  });
}

function readDisplay(value: unknown): ShowDraft[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (typeof item === 'string') return [{ name: item, decimals: '' }];
    if (!isRecord(item)) return [];
    const entries = Object.entries(item);
    const first = entries[0];
    if (entries.length !== 1 || first === undefined) return [];
    const [name, how] = first;
    const decimals = isRecord(how) ? textOf(how['decimals']) : '';
    return [{ name, decimals: /^([0-9]|10)$/.test(decimals) ? decimals : '' }];
  });
}

function readLeaderboard(
  node: Named,
  columns: Named[],
  lines: Readonly<Record<string, string>>,
): LeaderboardDraft {
  const audience = isRecord(node['audience']) ? node['audience'] : {};
  const rows = readRows(audience['rows']);
  return {
    id: nextId('leaderboard'),
    key: textOf(node['key']),
    title: textOf(node['title']),
    saved: true,
    who: readWho(audience['who']),
    rows: rows.rows,
    top: rows.top,
    columns: readColumns(columns, lines),
    sort: readSort(node['sort']),
    display: readDisplay(node['display']),
  };
}

function readFreeze(value: unknown): FreezeDraft {
  if (value === undefined) return FREEZE_OFF;
  if (!isRecord(value)) return { ...FREEZE_OFF, locked: true };
  const from = localOf(value['from']);
  if (from === '') return { ...FREEZE_OFF, locked: true };
  if (value['until'] === 'organisers') {
    return { locked: false, on: true, from, untilManager: true, until: '' };
  }
  const until = localOf(value['until']);
  if (until === '') return { ...FREEZE_OFF, locked: true };
  return { locked: false, on: true, from, untilManager: false, until };
}

/** Each stored column's line, as the server prints it, by its leaderboard's key and its name. */
export type StoredColumns = Readonly<Record<string, Readonly<Record<string, string>>>>;

/**
 * The leaderboards and the freeze as the form edits them, or null when the
 * leaderboards or a leaderboard's columns are not in the shape the form reads.
 */
export function readLeaderboards(
  values: Values,
  formulas: StoredColumns = {},
): LeaderboardsAndFreeze | null {
  const leaderboards = entriesAt(values, ['leaderboards']);
  if (leaderboards === null) return null;
  const read: LeaderboardDraft[] = [];
  for (const leaderboard of leaderboards) {
    const columns = entriesAt(leaderboard, ['columns']);
    if (columns === null) return null;
    read.push(
      readLeaderboard(leaderboard, columns, formulas[textOf(leaderboard['key'])] ?? {}),
    );
  }
  return { leaderboards: read, freeze: readFreeze(values['freeze']) };
}

/** The contest's task ids, which a leaderboard key may not reuse. */
export function taskIds(values: Values): string[] {
  return (entriesAt(values, ['tasks']) ?? []).flatMap((item) => {
    const id = textOf(item['id']);
    return id === '' ? [] : [id];
  });
}

/** A value a task gives, as a leaderboard reads it: by name, and whether it is text. */
export type GivenValue = { name: string; text: boolean };

/**
 * What each task the contest lists gives a leaderboard, by task id; null for
 * a task whose request cannot be read, whose values are then not known.
 */
export type TaskGives = Readonly<Record<string, readonly GivenValue[] | null>>;

/**
 * The values a task's request gives, the names under `scoring.values`, as
 * `t.v` on a leaderboard reads them. Whether one gives text is `text`, the
 * names the task's workflow form says do; a formula is not read to guess.
 * Null when `text` is null because the form does not know, so the values
 * are not known.
 */
export function givenValues(
  request: Values,
  text: ReadonlySet<string> | null,
): GivenValue[] | null {
  const scoring = valueAt(request, ['scoring', 'values']);
  const names = isRecord(scoring) ? Object.keys(scoring) : [];
  if (names.length === 0) return [];
  if (text === null) return null;
  return names.map((name) => ({ name, text: text.has(name) }));
}

/** The contest's end, an hour earlier, as the time field holds it. Empty when the end is not a time. */
export function hourBefore(end: unknown): string {
  const at = instantOf(end);
  if (at === null) return '';
  return localOf(new Date(at - 60 * 60 * 1000).toISOString());
}

/**
 * The rows one contestant would be cut to. `own` is their row with no place.
 * A top count keeps the rows tied with the last of them, then their own row
 * when it was past the cut. The organisers read has every row, so the cut is applied here.
 */
export function previewRows<
  T extends { place: number | null; contestant: { id: string } },
>(rows: readonly T[], contestant: string, kind: RowsKind, top: number): T[] {
  if (kind === 'own') {
    return rows
      .filter((row) => row.contestant.id === contestant)
      .map((row) => ({ ...row, place: null }));
  }
  if (kind !== 'top' || !Number.isInteger(top) || top < 1) return [...rows];
  const kept = rows.slice(0, top);
  const last = kept[kept.length - 1];
  let index = top;
  while (
    index < rows.length &&
    last !== undefined &&
    last.place !== null &&
    rows[index]?.place === last.place
  ) {
    const next = rows[index];
    if (next !== undefined) kept.push(next);
    index += 1;
  }
  if (!kept.some((row) => row.contestant.id === contestant)) {
    const mine = rows.find((row) => row.contestant.id === contestant);
    if (mine !== undefined) kept.push(mine);
  }
  return kept;
}

/**
 * What a leaderboard's formulas may name, as the editor colours it and
 * offers it: its columns; each task's results, and on each of them, `t.v`,
 * the values the task gives and the facts a leaderboard reads
 * (`leaderboard_facts`), as the server resolves them; and the other
 * leaderboards' columns. `kinds` is what each column gives as the server
 * last said, by its name on this leaderboard and `leaderboard.column` on another: one
 * giving text or a submission is coloured so.
 */
export function leaderboardScope(
  leaderboard: LeaderboardDraft,
  leaderboards: readonly LeaderboardDraft[],
  tasks: readonly string[],
  gives: TaskGives,
  facts: readonly string[],
  kinds: Readonly<Record<string, string>>,
): FormulaScope {
  const fields: Record<string, 'number' | 'text'> = {};
  for (const fact of facts) fields[fact] = 'number';
  // A formula writes each `-` of a task, a leaderboard or a column as `_`;
  // the scope holds the written names and the real ones they stand for.
  const real: Record<string, string> = {};
  const write = (name: string): string => {
    const text = written(name);
    if (text !== name) real[text] ??= name;
    return text;
  };
  const each: string[] = [];
  const textValues: string[] = [];
  const sets = tasks.map(write);
  for (const task of sets) {
    for (const value of gives[real[task] ?? task] ?? []) {
      fields[value.name] ??= value.text ? 'text' : 'number';
      each.push(`${task}.${value.name}`);
      if (value.text) textValues.push(`${task}.${value.name}`);
    }
    for (const fact of facts) each.push(`${task}.${fact}`);
  }
  const others = leaderboards.filter(
    (item) => item.key !== '' && item.key !== leaderboard.key,
  );
  for (const other of others) {
    for (const column of other.columns) {
      const pair = `${written(other.key)}.${written(column.name)}`;
      if (column.name !== '' && pair !== `${other.key}.${column.name}`)
        real[pair] ??= `${other.key}.${column.name}`;
    }
  }
  const given = (kind: string) => [
    ...leaderboard.columns
      .filter((column) => column.name !== '' && kinds[column.name] === kind)
      .map((column) => written(column.name)),
    ...others.flatMap((other) =>
      other.columns
        .filter((column) => kinds[`${other.key}.${column.name}`] === kind)
        .map((column) => `${written(other.key)}.${written(column.name)}`),
    ),
  ];
  return {
    where: 'leaderboard',
    names: leaderboard.columns
      .map((column) => column.name)
      .filter((name) => name !== '')
      .map(write),
    each,
    sets,
    leaderboards: others.map((item) => write(item.key)),
    leaderboardColumns: Object.fromEntries(
      others.map((item) => [
        written(item.key),
        item.columns
          .filter((column) => column.name !== '')
          .map((column) => written(column.name)),
      ]),
    ),
    texts: [...given('text'), ...textValues],
    picks: given('submission'),
    fields,
    real,
  };
}

/**
 * A column with its line edited to `text`: its tree waits for the server's
 * check of the line. An emptied line has no tree.
 */
export function withColumnLine(column: ColumnDraft, text: string): ColumnDraft {
  return text.trim() === ''
    ? { ...column, text, tree: null, built: text }
    : { ...column, text };
}

/**
 * A column with the tree of the server's answer, when it is for the line as
 * it stands and the line's tree is not already the server's for it there.
 */
function withColumnAnswer(column: ColumnDraft, answer: FormulaAnswer): ColumnDraft {
  if (answer.text !== column.text || stands(column, answer.at)) return column;
  return {
    ...column,
    tree: treeOf(answer.tree),
    built: column.text,
    at: answer.at,
  };
}

/** The draft with each column's line taking the server's answer for it, by the column's key. */
export function commit(
  draft: LeaderboardsAndFreeze,
  answers: ReadonlyMap<string, FormulaAnswer>,
): LeaderboardsAndFreeze {
  return {
    ...draft,
    leaderboards: draft.leaderboards.map((leaderboard) => ({
      ...leaderboard,
      columns: leaderboard.columns.map((column) => {
        const answer = answers.get(column.key);
        return answer === undefined ? column : withColumnAnswer(column, answer);
      }),
    })),
  };
}

function snapshot(draft: LeaderboardsAndFreeze) {
  return {
    leaderboards: draft.leaderboards.map((leaderboard) => ({
      key: leaderboard.key,
      title: leaderboard.title,
      who: leaderboard.who,
      rows: leaderboard.rows,
      top: leaderboard.top,
      columns: leaderboard.columns.map((column) => ({
        name: column.name,
        tree: column.tree,
      })),
      sort: leaderboard.sort,
      display: leaderboard.display,
    })),
    freeze: {
      on: draft.freeze.on,
      from: draft.freeze.from,
      untilManager: draft.freeze.untilManager,
      until: draft.freeze.until,
    },
  };
}

function sameLeaderboards(
  before: LeaderboardsAndFreeze,
  after: LeaderboardsAndFreeze,
): boolean {
  return (
    JSON.stringify(snapshot(before).leaderboards) ===
    JSON.stringify(snapshot(after).leaderboards)
  );
}

function sameFreeze(
  before: LeaderboardsAndFreeze,
  after: LeaderboardsAndFreeze,
): boolean {
  return (
    JSON.stringify(snapshot(before).freeze) === JSON.stringify(snapshot(after).freeze)
  );
}

/** A number typed into a field, or its text for the server to refuse. */
function numberOrText(text: string): number | string {
  const value = numberOf(text);
  return value === undefined || !Number.isFinite(value) ? text : value;
}

/** A leaderboard as the values hold it. Every column is sent, a nameless or empty one too. */
const LEADERBOARD_KEYS = new Set([
  'key',
  'title',
  'audience',
  'columns',
  'sort',
  'display',
]);

function leaderboardValue(leaderboard: LeaderboardDraft): Named {
  const value: Named = { key: leaderboard.key };
  if (leaderboard.title !== '') value['title'] = leaderboard.title;
  // Only what differs from the defaults, organisers and every row, is written.
  if (leaderboard.who !== 'organisers' || leaderboard.rows !== 'all') {
    const audience: Record<string, unknown> = {};
    if (leaderboard.who !== 'organisers') audience['who'] = leaderboard.who;
    if (leaderboard.rows !== 'all')
      audience['rows'] =
        leaderboard.rows === 'top' ? numberOrText(leaderboard.top) : leaderboard.rows;
    value['audience'] = audience;
  }
  value['columns'] = leaderboard.columns.map((column) =>
    column.tree === null
      ? { name: column.name }
      : { name: column.name, formula: formulaValue(column.tree) },
  );
  if (leaderboard.sort.length > 0) {
    value['sort'] = leaderboard.sort.map((item) => ({ [item.name]: item.way }));
  }
  if (leaderboard.display.length > 0) {
    value['display'] = leaderboard.display.map((item) =>
      item.decimals === ''
        ? item.name
        : { [item.name]: { decimals: numberOrText(item.decimals) } },
    );
  }
  return value;
}

function freezeValue(freeze: FreezeDraft): Record<string, string> | undefined {
  if (!freeze.on) return undefined;
  const value: Record<string, string> = {};
  const from = isoOf(freeze.from);
  const until = freeze.untilManager ? 'organisers' : isoOf(freeze.until);
  if (from !== undefined) value['from'] = from;
  if (until !== undefined) value['until'] = until;
  return value;
}

/**
 * Write the leaderboards into the values when they changed. A leaderboard left as
 * it was keeps its entry as read; one changed is written afresh, keeping an
 * audience written as it stands, such as `{who: organisers}`.
 */
export function writeLeaderboards(
  values: Values,
  before: LeaderboardsAndFreeze,
  after: LeaderboardsAndFreeze,
): void {
  if (sameLeaderboards(before, after)) return;
  const stored = entriesAt(values, ['leaderboards']) ?? [];
  const was = new Map(
    before.leaderboards.map(
      (leaderboard, at) =>
        [leaderboard.id, { leaderboard, entry: stored[at] }] as const,
    ),
  );
  const leaderboards = after.leaderboards.map((leaderboard) => {
    const value = leaderboardValue(leaderboard);
    const old = was.get(leaderboard.id);
    if (old?.entry === undefined) return value;
    if (JSON.stringify(leaderboardValue(old.leaderboard)) === JSON.stringify(value))
      return old.entry;
    // Keys the form does not edit stay as read.
    for (const [key, kept] of Object.entries(old.entry)) {
      if (!LEADERBOARD_KEYS.has(key)) value[key] = kept;
    }
    const audience = old.entry['audience'];
    if (
      audience !== undefined &&
      old.leaderboard.who === leaderboard.who &&
      old.leaderboard.rows === leaderboard.rows &&
      (leaderboard.rows !== 'top' || old.leaderboard.top === leaderboard.top)
    )
      value['audience'] = audience;
    return value;
  });
  writeAt(
    values,
    ['leaderboards'],
    leaderboards.length === 0 ? undefined : leaderboards,
  );
}

/** Write the freeze when it changed. A freeze that could not be read stays until it is set again. */
export function writeFreeze(
  values: Values,
  before: LeaderboardsAndFreeze,
  after: LeaderboardsAndFreeze,
): void {
  if ((before.freeze.locked && !after.freeze.on) || sameFreeze(before, after)) return;
  writeAt(values, ['freeze'], freezeValue(after.freeze));
}
