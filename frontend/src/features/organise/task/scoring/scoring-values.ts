import type { Catalogue, DefinitionError } from '@/api/schema';
import { stands, type BuiltLine, type FormulaAnswer } from '../../formula/check';
import { renamedLine } from '../../formula/pieces';
import { type Tree, treeOf, formulaValue } from '../../formula/tree';
import { isUnder } from '../../shared/problem-path';
import {
  freshKey,
  isRecord,
  numberOf,
  scalarOf,
  textOf,
  writeAt,
  type Values,
} from '../../shared/values';
import type { ScoreGroup } from './groups';
import { readShow, showLists, type Show } from './show';

/**
 * One value: its line, and the tree a save writes, which is the server's
 * for the line `built` at the place `at`: the stored tree, read with the
 * server's text for it, until the line is edited, then the server's check of
 * the edited line, once it has answered for that text at the line's place
 * as it stands.
 */
export type ScoreValue = BuiltLine & {
  key: string;
  name: string;
  tree: Tree | null;
};

/** One check: a made-up submission and what it should get. */
export type CheckDraft = {
  key: string;
  /** A contestant input's value. One given in parts is one entry per part, in order. */
  submit: Record<string, string | string[]>;
  values: { name: string; expected: string }[];
};

/**
 * A value typed into a field as the input `input` declares it: a number, a
 * boolean or text. With the type not known, whatever the text reads as. A
 * group's `pick` names a run's value, which for a contestant's input given
 * in parts is its part's number.
 */
export type Typed = (input: string, text: string, pick?: boolean) => unknown;

const guessed: Typed = (_input, text) => scalarOf(text) ?? text;

function readPicks(entry: unknown): Record<string, string[]> {
  if (!isRecord(entry)) return {};
  const picks: Record<string, string[]> = {};
  for (const [input, value] of Object.entries(entry)) {
    if (Array.isArray(value)) {
      picks[input] = value.map(textOf).filter((item) => item !== '');
    } else {
      const text = textOf(value);
      if (text !== '') picks[input] = [text];
    }
  }
  return picks;
}

export type ScoringRead = {
  scoreGroups: ScoreGroup[];
  scoreValues: ScoreValue[];
  show: Show;
  checks: CheckDraft[];
};

/** A mapping the request may leave out, read as empty. */
function mappingAt(node: Record<string, unknown>, key: string): [string, unknown][] {
  const found = node[key];
  return isRecord(found) ? Object.entries(found) : [];
}

/** Each stored value's line, as the server prints it, by name. */
export type StoredLines = Readonly<Record<string, { text: string }>>;

/**
 * `scoring` and `checks` as the cards show them. The request gives groups as
 * `{name: picks}` and values as `{name: tree}`; `formulas` each value's line.
 */
export function readScoring(settings: Values, formulas: StoredLines = {}): ScoringRead {
  const scoring = settings['scoring'];
  const show = readShow(isRecord(scoring) ? scoring['show'] : undefined);
  const scoreGroups: ScoreGroup[] = [];
  const scoreValues: ScoreValue[] = [];
  if (isRecord(scoring)) {
    for (const [name, picks] of mappingAt(scoring, 'groups')) {
      if (name === 'all') continue;
      scoreGroups.push({
        key: freshKey('g'),
        name,
        picks: readPicks(picks),
        none: false,
      });
    }
    for (const [name, tree] of mappingAt(scoring, 'values')) {
      const text = formulas[name]?.text ?? '';
      scoreValues.push({
        key: freshKey('v'),
        name,
        text,
        tree: treeOf(tree),
        built: text,
      });
    }
  }
  const checksNode = settings['checks'];
  const checks: CheckDraft[] = [];
  if (Array.isArray(checksNode)) {
    for (const item of checksNode.filter(isRecord)) {
      const submit = isRecord(item['submit']) ? item['submit'] : {};
      const expect = isRecord(item['expect']) ? item['expect'] : {};
      const values = Object.entries(expect).map(([name, value]) => ({
        name,
        expected: textOf(value),
      }));
      checks.push({
        key: freshKey('c'),
        submit: Object.fromEntries(
          Object.entries(submit).map(([name, value]) => [
            name,
            Array.isArray(value) ? value.map(textOf) : textOf(value),
          ]),
        ),
        values,
      });
    }
  }
  return { scoreGroups, scoreValues, show, checks };
}

/**
 * A group's picks as the values hold them, each value as the input declares
 * it, as `typed` gives it: the server matches a pick to a run's value by type,
 * so a number input's `{seed: 1}` is not the text "1".
 */
function pickEntry(
  picks: Record<string, string[]>,
  typed: Typed,
): Record<string, unknown> {
  const entry: Record<string, unknown> = {};
  for (const [input, given] of Object.entries(picks)) {
    const values = given.map((value) => typed(input, value, true) ?? value);
    if (values.length === 1) entry[input] = values[0];
    else if (values.length > 1) entry[input] = values;
  }
  return entry;
}

/**
 * A value with its line edited to `text`: its tree waits for the server's
 * check of the line. An emptied line has no tree, so it does not spring
 * back to the one read.
 */
export function withLine(value: ScoreValue, text: string): ScoreValue {
  return text.trim() === ''
    ? { ...value, text, tree: null, built: text }
    : { ...value, text };
}

/**
 * A value with the tree of the server's answer, when it is for the line as
 * it stands and the line's tree is not already the server's for it there.
 */
export function withAnswer(value: ScoreValue, answer: FormulaAnswer): ScoreValue {
  if (answer.text !== value.text || stands(value, answer.at)) return value;
  return {
    ...value,
    tree: treeOf(answer.tree),
    built: value.text,
    at: answer.at,
  };
}

/**
 * Write `scoring` and `checks` into the request, each when it changed. Every
 * group and value is sent as it is, one with no name or no runs too, for the
 * server to refuse at its name; two with one name are kept from saving by the
 * card, as a mapping holds one.
 */
export function writeScoring(
  values: Values,
  before: ScoringRead,
  after: ScoringRead,
  typed: Typed = guessed,
  /** The values that give text, whose expected value a check writes as text. */
  texts: ReadonlySet<string> = new Set(),
): void {
  if (
    JSON.stringify(scoringOf(before, typed)) !== JSON.stringify(scoringOf(after, typed))
  ) {
    const written = scoringOf(after, typed);
    for (const part of ['groups', 'values', 'show'] as const) {
      writeAt(values, ['scoring', part], written[part], { prune: true });
    }
  }
  if (
    JSON.stringify(checksOf(before.checks, typed, texts)) !==
    JSON.stringify(checksOf(after.checks, typed, texts))
  ) {
    const written = checksOf(after.checks, typed, texts);
    writeAt(values, ['checks'], written.length === 0 ? undefined : written, {
      prune: true,
    });
  }
}

function scoringOf(read: ScoringRead, typed: Typed) {
  const groups = Object.fromEntries(
    read.scoreGroups.map((group) => [group.name, pickEntry(group.picks, typed)]),
  );
  // A value with no formula is sent as null, for the server to refuse at its name.
  const values = Object.fromEntries(
    read.scoreValues.map(({ name, tree }) => [name, formulaValue(tree)]),
  );
  // An empty part is left out, as the server reads none as empty.
  const show = showLists(read.show);
  const written: { groups?: unknown; values?: unknown; show?: unknown } = {};
  if (read.scoreGroups.length > 0) written.groups = groups;
  if (read.scoreValues.length > 0) written.values = values;
  if (show !== undefined) written.show = show;
  return written;
}

/**
 * Each check as the request writes it, each input's value as `typed` gives it,
 * the input's declared type: a number as a number, not the text "5"; and
 * each value it expects as the value gives it, text for a value in `texts`.
 */
function checksOf(
  checks: CheckDraft[],
  typed: Typed,
  texts: ReadonlySet<string>,
): unknown[] {
  return checks.map((check) => {
    const submit: Record<string, unknown> = {};
    for (const [input, given] of Object.entries(check.submit)) {
      const value = Array.isArray(given)
        ? given.map((part) => typed(input, part) ?? part)
        : typed(input, given);
      if (value !== undefined) submit[input] = value;
    }
    const expect: Record<string, unknown> = {};
    for (const value of check.values) {
      if (value.name.trim() === '') continue;
      const number = texts.has(value.name.trim())
        ? undefined
        : numberOf(value.expected);
      expect[value.name.trim()] =
        number !== undefined && Number.isFinite(number) ? number : value.expected;
    }
    return { submit, expect };
  });
}

/**
 * What the server said of each group and value, by its key: the problems at
 * its name, such as a name another has, none, or a group that picks no run.
 * A value's problems inside its formula are marked on the formula instead.
 */
export function troublesOf(
  groups: ScoreGroup[],
  values: ScoreValue[],
  errors: readonly DefinitionError[],
): Map<string, string> {
  const troubles = new Map<string, string>();
  const said = (path: readonly (string | number)[], exact: boolean) =>
    errors
      .filter(
        (error) =>
          isUnder(error.path, path) && (!exact || error.path.length === path.length),
      )
      .map((error) => error.message)
      .join(' ');
  for (const group of groups) {
    const message = said(['scoring', 'groups', group.name], false);
    if (message !== '') troubles.set(group.key, message);
  }
  for (const value of values) {
    const message = said(['scoring', 'values', value.name], true);
    if (message !== '') troubles.set(value.key, message);
  }
  return troubles;
}

/**
 * Other values' lines, with each piece that names `from` written `to`, once
 * `to` is free to take; null when nothing is to change.
 */
export function renamed(
  values: ScoreValue[],
  from: string,
  to: string,
  catalogue: Catalogue,
): ScoreValue[] | null {
  if (from === to || from.trim() === '' || to.trim() === '') return null;
  // The caller has already given this value its new name, so one `to` is itself.
  if (values.filter((value) => value.name === to).length > 1) return null;
  return values.map((value) => {
    if (value.name === to) return value;
    const text = renamedLine(value.text, from, to, 'task', catalogue);
    return text === value.text ? value : withLine(value, text);
  });
}

export function withoutInChecks(checks: CheckDraft[], name: string): CheckDraft[] {
  return checks.map((check) => ({
    ...check,
    values: check.values.filter((value) => value.name !== name),
  }));
}

export function renamedInChecks(
  checks: CheckDraft[],
  from: string,
  to: string,
): CheckDraft[] {
  return checks.map((check) => ({
    ...check,
    values: check.values.map((value) =>
      value.name === from ? { ...value, name: to } : value,
    ),
  }));
}
