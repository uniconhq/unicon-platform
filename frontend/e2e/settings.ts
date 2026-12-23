import { parse } from 'yaml';
import type { components } from '../src/api/schema';
import type { Page } from '@playwright/test';
import { answerFor, columnLines, storedLines } from '../src/test/formulas';

type Values = Record<string, unknown>;

function isMapping(value: unknown): value is Values {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * A contest's settings, written as `contest.yaml`, as the server gives them to
 * a form: the file's data with `leaderboards` as `[{key, ...}]` and each
 * leaderboard's `columns` as `[{name, formula}]`.
 */
export function contestValuesOf(text: string): Values {
  const data = parse(text, { version: '1.2', schema: 'core' }) as Values;
  const leaderboards = data['leaderboards'];
  if (isMapping(leaderboards))
    data['leaderboards'] = Object.entries(leaderboards).map(([key, leaderboard]) => {
      const entry: Values = { key, ...(leaderboard as Values) };
      const columns = entry['columns'];
      if (isMapping(columns))
        entry['columns'] = Object.entries(columns).map(([name, formula]) => ({
          name,
          formula,
        }));
      return entry;
    });
  return data;
}

/** A contest form's values as the file holds them, each named list a mapping again. */
export function contestFileOf(values: Values): Values {
  const data = structuredClone(values);
  const leaderboards = data['leaderboards'];
  if (Array.isArray(leaderboards))
    data['leaderboards'] = Object.fromEntries(
      leaderboards.map((leaderboard: Values) => {
        const { key, columns, ...rest } = leaderboard;
        return [
          String(key),
          Array.isArray(columns)
            ? {
                ...rest,
                columns: Object.fromEntries(
                  columns.map((column: Values) => [column['name'], column['formula']]),
                ),
              }
            : rest,
        ];
      }),
    );
  return data;
}

/**
 * Settings as the server answers them for a form, read at `token`, each
 * leaderboard column with its line, plainly or as `lines` says by
 * `leaderboard.column`.
 */
export function settingsOf(
  values: Values,
  token: string,
  lines: Readonly<Record<string, string>> = {},
): components['schemas']['Settings'] {
  return {
    values,
    unreadable: null,
    token,
    version: 'v0',
    machines: [{ id: 'ours', name: 'Our machines (Unicon)' }],
    pool: 'ours',
    formulas: columnLines(values, lines),
    opening: [],
    defaults: {
      ways: [{ signup: {} }],
      approval: { invite: 'auto', signup: 'manual' },
    },
  };
}

/**
 * A task's request as the server answers it, read at `token`, each value
 * with its line, plainly or as `lines` says by name.
 */
export function taskRequestOf(
  request: Values,
  token: string,
  lines: Readonly<Record<string, string>> = {},
): components['schemas']['TaskRequest'] {
  return { request, token, version: 'v0', formulas: storedLines(request, lines) };
}

/** A workflow's draft as the server answers it, read from `text` at `token`. */
export function workflowDraftOf(
  text: string,
  token: string,
): components['schemas']['WorkflowDraft'] {
  const request = parse(text, { version: '1.2', schema: 'core' }) as Values;
  return { request, token, revision: null };
}

/** A workflow version as the server answers it: its request and the inputs it declares. */
export function workflowVersionOf(
  text: string,
  inputs: components['schemas']['DeclaredInput'][] = [],
): components['schemas']['VersionContent'] {
  return { request: parse(text, { version: '1.2', schema: 'core' }) as Values, inputs };
}

/**
 * The server's formula check, answering each line plainly, or as `answers`
 * says by its text: the page reads a line's tree, problems and words from it.
 */
export async function formulaChecks(
  page: Page,
  answers: Readonly<
    Record<string, Partial<components['schemas']['CheckedFormula']>>
  > = {},
): Promise<void> {
  await page.route('**/api/v1/formulas/check', (route) => {
    const body = route
      .request()
      .postDataJSON() as components['schemas']['CheckFormula'];
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(answerFor(body, answers[body.text])),
    });
  });
}
