import type { InputValues, PartValues } from './task-values';

/** A part as the organiser's pages name it: "Part 2", or "Part 2: Big grid". */
export function partName(number: number, part: PartValues | undefined): string {
  const title = part?.title.trim() ?? '';
  return `Part ${String(number)}${title === '' ? '' : `: ${title}`}`;
}

/** A contestant's input given in parts, so a check gives one value per part. */
export function inParts(inputs: readonly InputValues[]): InputValues[] {
  return inputs.filter(
    (input) => input.give === 'contestant' && input.parts.length > 0,
  );
}

/** A contestant's input given once. */
export function contestantInputs(inputs: InputValues[]): InputValues[] {
  return inputs.filter(
    (input) =>
      (input.give === 'contestant' ||
        (input.give === undefined && input.kind === 'details')) &&
      input.parts.length === 0,
  );
}
