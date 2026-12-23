import { isApiError, type ApiError } from '@/api/problem';
import type { DefinitionError, SaveEffect } from '@/api/schema';

/**
 * The members a refusal carries beside its detail: `admin_only` its `keys`,
 * `reserved_path` its `paths`, `confirmation_required` its `changes`,
 * `invalid_definition` its `errors` and `invalid_path` its `path`.
 */
export function stringsOf(error: ApiError, member: string): string[] {
  const value = error.extensions[member];
  if (typeof value === 'string') return [value];
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === 'string');
}

/** Null for a contest's or an extension's question, which has no `summary`. */
export function effectOf(error: ApiError): SaveEffect | null {
  const summary = error.extensions['summary'];
  if (typeof summary !== 'string') return null;
  return {
    summary,
    results_change: error.extensions['results_change'] === true,
    runs_again: stringsOf(error, 'runs_again'),
    scores: stringsOf(error, 'scores'),
    reading: stringsOf(error, 'reading'),
  };
}

/**
 * What a `confirmation_required` was worked out from, the head and the
 * latest publication, which a confirmation sends back as `asked` so it
 * stands for nothing saved since; undefined for an extension's question,
 * which has none.
 */
export function askedOf(error: ApiError): string | undefined {
  const asked = error.extensions['asked'];
  return typeof asked === 'string' ? asked : undefined;
}

/** What someone else changed meanwhile says now, or null for any other refusal. */
export function nowOf<T extends object>(error: unknown, code: string): T | null {
  if (!isApiError(error) || error.code !== code) return null;
  return error.extensions['now'] as T;
}

export function definitionErrorsOf(error: ApiError): DefinitionError[] {
  const value = error.extensions['errors'];
  if (!Array.isArray(value)) return [];
  return value.filter(
    (item): item is DefinitionError =>
      typeof item === 'object' &&
      item !== null &&
      Array.isArray((item as DefinitionError).path) &&
      typeof (item as DefinitionError).message === 'string',
  );
}
