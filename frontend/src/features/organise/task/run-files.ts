import { emptyRow, type RunsValues } from '../forms/task-values';

function stemOf(path: string) {
  const dot = path.lastIndexOf('.');
  const slash = path.lastIndexOf('/');
  return dot > slash
    ? { stem: path.slice(0, dot), ending: path.slice(dot + 1).toLowerCase() }
    : { stem: path, ending: '' };
}

/**
 * Pair endings to existing columns, reusing a matching row or an empty row;
 * a new row names part 1 of each input in `parted`.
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
  const pairs: { file: File; row: number; input: string }[] = [];
  const problems: string[] = [];
  const assigned = new Set<string>();
  for (const file of files) {
    const path = file.name;
    const { stem, ending } = stemOf(path);
    const matches =
      columns.length === 1
        ? [...columns]
        : columns.filter((input) => input === ending || endings.get(input) === ending);
    const input = matches.length === 1 ? matches[0] : undefined;
    if (input === undefined) {
      problems.push(`No column matches ${file.name}.`);
      continue;
    }
    let row = next.rows.findIndex((entry) =>
      columns.some((id) => {
        const value = entry.cells[id] ?? '';
        return value !== '' && stemOf(value).stem === stem;
      }),
    );
    if (row < 0)
      row = next.rows.findIndex((entry) => columns.every((id) => !entry.cells[id]));
    if (row < 0) {
      row = next.rows.length;
      next.rows.push(emptyRow(runs.inputs, parted));
    }
    const entry = next.rows[row];
    if (entry === undefined) throw new Error('A paired run row must exist.');
    const cell = `${String(row)}:${input}`;
    if (assigned.has(cell)) {
      problems.push(`Two files fill the same cell: ${file.name}.`);
      continue;
    }
    assigned.add(cell);
    next.rows[row] = { cells: { ...entry.cells, [input]: path } };
    pairs.push({ file, row, input });
  }
  return { runs: next, pairs, problems };
}
