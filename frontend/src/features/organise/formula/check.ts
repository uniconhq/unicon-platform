import { useDebouncedValue } from '@mantine/hooks';
import { useMemo, useState } from 'react';
import { useQueries } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import type { CheckFormula, CheckedFormula } from '@/api/schema';
import { describeError } from '@/api/describe-error';
import { toApiError } from '@/api/problem';
import type { Span } from './pieces';

/** Where a line is checked: its place, as `POST /formulas/check` takes it, without its text. */
export type FormulaPlace = Omit<CheckFormula, 'text'>;

/**
 * The server's answer for a line, with the text it was asked about and `at`,
 * the place it was checked at (`placeKey`): a line's tree depends on both,
 * as `sum(small.score)` reads otherwise once `small` is a group.
 */
export type FormulaAnswer = CheckedFormula & { text: string; at: string };

/** One line to check: `key` names it for as long as it is edited. */
export type FormulaLineCheck = {
  key: string;
  text: string;
  /** None while the page cannot say yet what the line may read: it is not checked. */
  place: FormulaPlace | null;
};

/**
 * The server's check of a line as it stands at its place. `checking`
 * includes the moment before it is sent.
 */
export type LineCheck =
  | { state: 'unasked' }
  | { state: 'checking' }
  | { state: 'failed'; reason: string; retry: () => void }
  | { state: 'answered'; answer: FormulaAnswer };

/** The checks of a form's lines, each by its key. */
export type FormulaChecks = {
  /** The latest answer, which is for an older text while the line is written. */
  latest: ReadonlyMap<string, FormulaAnswer>;
  /** The check of the line as it stands at its place. */
  now: ReadonlyMap<string, LineCheck>;
};

/**
 * A line as a form keeps it: its text, and what its tree was built from,
 * the text `built`, at the place `at`. A line as read has no `at`: its
 * stored tree stands until the line is edited.
 */
export type BuiltLine = { text: string; built: string; at?: string };

/** What a save is held back by while an edited line has no check from the server yet. */
export const CHECKING = 'Checking formulas…';

/** How long a line stays the same before it is sent, in milliseconds. */
const SETTLE = 300;

/** A place as an answer names it, to tell one place from another. */
export function placeKey(place: FormulaPlace): string {
  return JSON.stringify(place);
}

/** Why a check failed: the server's sentence, or the page's words for a failure it made. */
function reasonOf(error: unknown): string {
  const found = toApiError(error);
  const said = found.status >= 400 ? found.detail : undefined;
  return said ?? `${describeError(found, found.title).title}.`;
}

/**
 * The server's check of one line at its place, writing nothing. Each answer
 * is kept, as it does not change while the page is open.
 */
function formulaCheckQuery(text: string, place: FormulaPlace) {
  return {
    queryKey: ['formula-check', text, place],
    queryFn: async ({ signal }: { signal: AbortSignal }): Promise<FormulaAnswer> => {
      const { data } = await apiClient.POST('/api/v1/formulas/check', {
        body: { ...place, text },
        signal,
      });
      if (data === undefined) throw new Error('The formula check gave no answer.');
      const problems = data.problems.map(
        ({ at: [start = 0, end = start], text: said }) => ({
          at: [start, end] as [number, number],
          text: said,
        }),
      );
      return { ...data, problems, text, at: placeKey(place) };
    },
    staleTime: Infinity,
    retry: false,
  } as const;
}

/**
 * Each line checked by the server once it has stayed the same for a moment.
 * A blank line, or one with no place, is not sent.
 */
export function useFormulaChecks(lines: readonly FormulaLineCheck[]): FormulaChecks {
  const [settled] = useDebouncedValue(JSON.stringify(lines), SETTLE);
  const asked = useMemo(() => JSON.parse(settled) as FormulaLineCheck[], [settled]);
  const results = useQueries({
    queries: asked.map((line) => ({
      ...formulaCheckQuery(line.text, line.place ?? { where: 'task' }),
      enabled: line.place !== null && line.text.trim() !== '',
    })),
  });
  const [kept, setKept] = useState<Readonly<Record<string, FormulaAnswer>>>({});
  const fresh: Record<string, FormulaAnswer> = {};
  asked.forEach((line, index) => {
    const data = results[index]?.data;
    if (data !== undefined && kept[line.key] !== data) fresh[line.key] = data;
  });
  if (Object.keys(fresh).length > 0) setKept({ ...kept, ...fresh });
  const latest = useMemo(() => new Map(Object.entries(kept)), [kept]);
  const now = new Map<string, LineCheck>();
  for (const line of lines) {
    if (line.place === null || line.text.trim() === '') {
      now.set(line.key, { state: 'unasked' });
      continue;
    }
    const index = asked.findIndex((each) => each.key === line.key);
    const sent = asked[index];
    const result = results[index];
    // A line still settling is as good as asked.
    if (
      sent === undefined ||
      result === undefined ||
      sent.text !== line.text ||
      sent.place === null ||
      placeKey(sent.place) !== placeKey(line.place)
    ) {
      now.set(line.key, { state: 'checking' });
    } else if (result.data !== undefined) {
      now.set(line.key, { state: 'answered', answer: result.data });
    } else if (result.isError) {
      const { refetch } = result;
      now.set(line.key, {
        state: 'failed',
        reason: reasonOf(result.error),
        retry: () => void refetch(),
      });
    } else {
      now.set(line.key, { state: 'checking' });
    }
  }
  return { latest, now };
}

/**
 * Whether a line's tree is the server's for it as it stands at the place
 * `at`: a blank line has none; a line as read keeps its stored tree until it
 * is edited; an edited one was built from its text at this place.
 */
export function stands(line: BuiltLine, at: string): boolean {
  return (
    line.text.trim() === '' ||
    (line.built === line.text && (line.at === undefined || line.at === at))
  );
}

/** The answer whose tree a line takes now: one for it as it stands that it has not taken. */
export function due(
  line: BuiltLine,
  check: LineCheck | undefined,
): FormulaAnswer | null {
  return check?.state === 'answered' && !stands(line, check.answer.at)
    ? check.answer
    : null;
}

/**
 * What holds a save back for a line, or none: `CHECKING` while the server
 * checks an edited line, whose tree a save writes; a line the server cannot
 * read, in the server's words, since a save could not hold what was typed;
 * and a line whose check failed, or cannot be asked, with no tree from its
 * text. A line with a tree from its text at another place saves that one
 * when its check at this place fails, so the text is never lost. `what`
 * names the line, such as `The formula of “total”`.
 */
export function saveBlocker(
  what: string,
  line: BuiltLine,
  tree: unknown,
  place: FormulaPlace | null,
  check: LineCheck | undefined,
): string | null {
  if (line.text.trim() === '') return null;
  const current =
    place === null ? line.built === line.text : stands(line, placeKey(place));
  if (current) {
    if (tree !== null) return null;
    const answer = check?.state === 'answered' ? check.answer : undefined;
    const problem = answer?.problems[0]?.text;
    return problem === undefined
      ? `${what} cannot be read.`
      : `${what} cannot be read: ${problem}`;
  }
  if (check?.state === 'failed') {
    return line.built === line.text
      ? null
      : `${what} could not be checked: ${check.reason} Check it again on its line.`;
  }
  if (check === undefined || check.state === 'unasked')
    return `${what} cannot be checked until what it reads is known.`;
  return CHECKING;
}

/**
 * A span of the server's, counted in the line's characters, as the editor
 * counts it, in UTF-16 units: a character past U+FFFF is two of them.
 */
export function spanIn(text: string, [start, end]: readonly [number, number]): Span {
  const units = (at: number) => [...text].slice(0, at).join('').length;
  return { from: units(start), to: units(end) };
}
