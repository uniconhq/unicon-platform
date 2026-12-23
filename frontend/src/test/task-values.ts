import { parse } from 'yaml';
import type { DeclaredInput } from '@/api/schema';

/** An input a task's workflow declares, required, with nothing more said of it. */
export function declared(
  id: string,
  type: string,
  more: Partial<DeclaredInput> = {},
): DeclaredInput {
  return {
    id,
    type,
    options: null,
    optional: false,
    title: null,
    help: null,
    unit: null,
    ...more,
  };
}

/** A task request written as YAML, for a test to read. */
export function requestOf(text: string): Record<string, unknown> {
  return (parse(text, { version: '1.2', schema: 'core' }) ?? {}) as Record<
    string,
    unknown
  >;
}
