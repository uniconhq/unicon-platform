import { lastPart } from '@/lib/last-part';
import { type RunsValues } from '../task-values';
import { emptyRow } from '../input-edits';

function stemOf(path: string) {
  const dot = path.lastIndexOf('.');
  const slash = path.lastIndexOf('/');
  return dot > slash
    ? { stem: path.slice(0, dot), ending: path.slice(dot + 1).toLowerCase() }
    : { stem: path, ending: '' };
}

/** The files of one name together, each by the column its ending picks. */
function pairedByName(
  files: File[],
  columns: readonly string[],
  endings: ReadonlyMap<string, string>,
) {
  const problems: string[] = [];
  const batch: { stem: string; cells: Map<string, File> }[] = [];
  for (const file of files) {
    const { stem, ending } = stemOf(file.name);
    const [input, ...others] =
      columns.length === 1
        ? columns
        : columns.filter((id) => id === ending || endings.get(id) === ending);
    if (input === undefined || others.length > 0) {
      problems.push(`No column matches ${file.name}.`);
      continue;
    }
    // With one column nothing pairs, so each file is a row of its own.
    const found =
      columns.length === 1 ? undefined : batch.find((each) => each.stem === stem);
    if (found === undefined) batch.push({ stem, cells: new Map([[input, file]]) });
    else if (found.cells.has(input))
      problems.push(
        `Two files fill the same cell: ${file.name}. Add one first, then the other.`,
      );
    else found.cells.set(input, file);
  }
  return { batch, problems };
}

/**
 * Pair the files of one batch with each other first: those of one name make
 * one row, their endings picking the columns. They fill the one row whose
 * saved files have their name and that has none of these yet, as the answer
 * to an input saved before, or an empty row; else they start a new row, which
 * names part 1 of each input in `parted`. A cell that has a file keeps it.
 */
export function pairRunFiles(
  files: File[],
  runs: RunsValues,
  columns: readonly string[],
  parted: readonly string[] = [],
) {
  const endings = new Map(
    columns.map((input) => {
      const sample = runs.rows
        .map((row) => row.cells[input] ?? '')
        .find((value) => stemOf(value).ending !== '');
      return [
        input,
        sample === undefined
          ? input === 'input'
            ? 'in'
            : input === 'answer'
              ? 'ans'
              : input
          : stemOf(sample).ending,
      ];
    }),
  );
  const next: RunsValues = {
    ...runs,
    rows: runs.rows.map((row) => ({ cells: { ...row.cells } })),
  };
  const { batch, problems } = pairedByName(files, columns, endings);
  const pairs: { file: File; row: number; input: string }[] = [];
  for (const { stem, cells } of batch) {
    // A saved file is in a folder of its own, so only the names tell a pair.
    const waiting = next.rows.flatMap((entry, at) =>
      [...cells.keys()].every((id) => !entry.cells[id]) &&
      columns.some((id) => {
        const value = lastPart(entry.cells[id] ?? '');
        return value !== '' && stemOf(value).stem === stem;
      })
        ? [at]
        : [],
    );
    let row = waiting.length === 1 ? (waiting[0] ?? -1) : -1;
    if (row < 0)
      row = next.rows.findIndex((entry) => columns.every((id) => !entry.cells[id]));
    if (row < 0) {
      row = next.rows.length;
      next.rows.push(emptyRow(runs.inputs, parted));
    }
    const entry = next.rows[row];
    if (entry === undefined) throw new Error('A paired run row must exist.');
    for (const input of columns) {
      const file = cells.get(input);
      if (file === undefined) continue;
      entry.cells[input] = file.name;
      pairs.push({ file, row, input });
    }
  }
  return { runs: next, pairs, problems };
}
