import type { InputValues, PartValues } from './task-values';

/** A part as the organiser's pages name it: "Part 2", or "Part 2: Big grid". */
export function partName(number: number, part: PartValues | undefined): string {
  const title = part?.title.trim() ?? '';
  return `Part ${String(number)}${title === '' ? '' : `: ${title}`}`;
}

/** An entrant's input given in parts, so a check gives one value per part. */
export function inParts(inputs: readonly InputValues[]): InputValues[] {
  return inputs.filter((input) => input.give === 'entrant' && input.parts.length > 0);
}

/** An entrant's input given once. */
export function entrantInputs(inputs: InputValues[]): InputValues[] {
  return inputs.filter(
    (input) =>
      (input.give === 'entrant' ||
        (input.give === undefined && input.kind === 'details')) &&
      input.parts.length === 0,
  );
}
