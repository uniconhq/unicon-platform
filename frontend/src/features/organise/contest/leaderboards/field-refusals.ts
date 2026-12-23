import type { DefinitionError } from '@/api/schema';
import { isUnder, type ProblemPath } from '../../shared/problem-path';

/**
 * Where in the settings a field of the form is: `freeze.from`, or a leaderboard's
 * `<key>.<part>`, its `<key>.columns.<name>` one column and `<key>.key` the
 * leaderboard as a whole, which holds its problems alone.
 */
function fieldPath(field: string): { at: ProblemPath; alone: boolean } {
  const parts = field.split('.');
  const [head = '', part] = parts;
  if (head === 'freeze') return { at: parts, alone: false };
  if (part === 'key') return { at: ['leaderboards', head], alone: true };
  if (part === 'columns') {
    return {
      at: ['leaderboards', head, 'columns', parts.slice(2).join('.')],
      alone: false,
    };
  }
  return { at: ['leaderboards', ...parts], alone: false };
}

function matches(field: string, path: ProblemPath): boolean {
  const { at, alone } = fieldPath(field);
  return isUnder(path, at) && (!alone || path.length === at.length);
}

export function messagesFor(
  field: string,
  refused: readonly DefinitionError[],
): string[] {
  return refused
    .filter((error) => matches(field, error.path))
    .map((error) => error.message);
}

/** What the last save was refused for inside a column's formula. */
export function notesFor(field: string, refused: readonly DefinitionError[]): string[] {
  const { at } = fieldPath(field);
  return refused
    .filter((error) => error.path.length > at.length && isUnder(error.path, at))
    .map((error) => error.message);
}
