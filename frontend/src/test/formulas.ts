import { http, HttpResponse } from 'msw';
import type { CheckFormula, CheckedFormula, TaskRequest } from '@/api/schema';

/**
 * The server's formula check and its lines for stored formulas, as a test
 * stands them in: the server reads a line into its tree, which the page does
 * not, so a test whose save writes a formula's tree says the answer for its
 * line. A line no test speaks for reads as the plainest tree it could be: a
 * number, a text, or a name.
 */

const NUMBER = /^-?[0-9]+(\.[0-9]+)?$/;
const TEXT = /^"([^"\\]*)"$/;
const NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;

/** The names a line reads, as written: every name but a block it calls. */
function namesIn(text: string): string[] {
  return [...text.matchAll(/([A-Za-z_][A-Za-z0-9_.]*)(\s*\()?/g)].flatMap((found) =>
    found[2] === undefined && found[1] !== undefined ? [found[1]] : [],
  );
}

function plainTree(text: string): unknown {
  const line = text.trim();
  if (NUMBER.test(line)) return Number(line);
  const quoted = TEXT.exec(line);
  if (quoted !== null) return { text: quoted[1] };
  if (NAME.test(line)) return { value: line };
  return null;
}

/** The server's answer for a line, the plainest one unless `answer` says otherwise. */
export function checked(
  text: string,
  answer: Partial<CheckedFormula> = {},
): CheckedFormula {
  const tree = plainTree(text);
  return {
    tree,
    problems: [],
    kind: TEXT.test(text.trim()) ? 'text' : 'number',
    words: null,
    names: namesIn(text),
    kinds: {},
    ...answer,
  };
}

/**
 * The answer for a body of `POST /formulas/check`: the plainest one unless
 * `answer` says otherwise, its own value or column giving what the line gives.
 */
export function answerFor(
  body: CheckFormula,
  answer: Partial<CheckedFormula> = {},
): CheckedFormula {
  const plain = checked(body.text);
  const own = body.task?.value ?? body.leaderboard?.column;
  const kinds = own === undefined || plain.kind === null ? {} : { [own]: plain.kind };
  return checked(body.text, { kinds, ...answer });
}

/**
 * `POST /formulas/check`, answering each line `answers` names as it says,
 * by its text, and any other plainly. Each body asked is kept in `asked`.
 */
export function formulaChecks(
  answers: Readonly<Record<string, Partial<CheckedFormula>>> = {},
  asked: CheckFormula[] = [],
) {
  return http.post('/api/v1/formulas/check', async ({ request }) => {
    const body = (await request.json()) as CheckFormula;
    asked.push(body);
    return HttpResponse.json(answerFor(body, answers[body.text]));
  });
}

/** A stored tree's line where it is a leaf a line writes plainly; empty otherwise. */
function plainLine(tree: unknown): string {
  if (typeof tree === 'number') return String(tree);
  if (typeof tree !== 'object' || tree === null || Array.isArray(tree)) return '';
  const entries: [string, unknown][] = Object.entries(tree as Record<string, unknown>);
  const [first] = entries;
  if (entries.length !== 1 || first === undefined) return '';
  const [key, value] = first;
  if (typeof value !== 'string') return '';
  if (key === 'text') return `"${value}"`;
  if (key === 'value' || key === 'fact') return value;
  return '';
}

/**
 * Each value of a task's request with its line as the server would give it,
 * plainly, or as `lines` says.
 */
export function storedLines(
  request: Record<string, unknown>,
  lines: Readonly<Record<string, string>> = {},
): TaskRequest['formulas'] {
  const scoring = request['scoring'];
  const values =
    typeof scoring === 'object' && scoring !== null && !Array.isArray(scoring)
      ? (scoring as Record<string, unknown>)['values']
      : undefined;
  if (typeof values !== 'object' || values === null || Array.isArray(values)) return {};
  return Object.fromEntries(
    Object.entries(values).map(([name, tree]) => {
      const text = lines[name] ?? plainLine(tree);
      return [name, { text, kind: TEXT.test(text) ? 'text' : 'number' }];
    }),
  );
}

/**
 * Each leaderboard column of contest settings as their form reads them with
 * its line as the server would give it, plainly, or as `lines` says by
 * `leaderboard.column`.
 */
export function columnLines(
  values: Record<string, unknown> | null,
  lines: Readonly<Record<string, string>> = {},
): Record<string, Record<string, string>> {
  const leaderboards = values?.['leaderboards'];
  if (!Array.isArray(leaderboards)) return {};
  return Object.fromEntries(
    leaderboards.flatMap((leaderboard: unknown) => {
      if (typeof leaderboard !== 'object' || leaderboard === null) return [];
      const { key, columns } = leaderboard as { key?: unknown; columns?: unknown };
      if (typeof key !== 'string' || !Array.isArray(columns)) return [];
      return [
        [
          key,
          Object.fromEntries(
            columns.flatMap((column: unknown) => {
              if (typeof column !== 'object' || column === null) return [];
              const { name, formula } = column as { name?: unknown; formula?: unknown };
              if (typeof name !== 'string') return [];
              return [[name, lines[`${key}.${name}`] ?? plainLine(formula ?? null)]];
            }),
          ),
        ],
      ];
    }),
  );
}
