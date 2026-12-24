import type { TaskValues } from '../task-values';

/**
 * A place of the task that names a file or a folder: an input's one value,
 * its cell in one run, or what one check submits for it. Rows count from 0,
 * and so does `part`, which is null for an input the contestant gives once.
 */
export type Spot =
  | { kind: 'input'; input: string }
  | { kind: 'run'; input: string; row: number }
  | { kind: 'check'; input: string; check: string; part: number | null };

type Named = Pick<TaskValues, 'inputs' | 'runs' | 'checks'>;

/** What the spot names, empty when it names nothing. */
export function valueAt(values: Named, spot: Spot): string {
  switch (spot.kind) {
    case 'input':
      return values.inputs.find(({ id }) => id === spot.input)?.value ?? '';
    case 'run':
      return values.runs.rows[spot.row]?.cells[spot.input] ?? '';
    case 'check': {
      const held = values.checks.find(({ key }) => key === spot.check)?.submit[
        spot.input
      ];
      if (Array.isArray(held)) return spot.part === null ? '' : (held[spot.part] ?? '');
      return spot.part === null ? (held ?? '') : '';
    }
  }
}

export function withValueAt<T extends Named>(values: T, spot: Spot, value: string): T {
  switch (spot.kind) {
    case 'input':
      return {
        ...values,
        inputs: values.inputs.map((input) =>
          input.id === spot.input ? { ...input, value } : input,
        ),
      };
    case 'run':
      return {
        ...values,
        runs: {
          ...values.runs,
          rows: values.runs.rows.map((run, row) =>
            row === spot.row ? { cells: { ...run.cells, [spot.input]: value } } : run,
          ),
        },
      };
    case 'check': {
      const { part } = spot;
      const parts = values.inputs.find(({ id }) => id === spot.input)?.parts ?? [];
      const listed = (held: string | string[] | undefined) =>
        parts.map((_, at) =>
          at === part ? value : ((Array.isArray(held) ? held[at] : undefined) ?? ''),
        );
      return {
        ...values,
        checks: values.checks.map((check) =>
          check.key === spot.check
            ? {
                ...check,
                submit: {
                  ...check.submit,
                  [spot.input]:
                    part === null ? value : listed(check.submit[spot.input]),
                },
              }
            : check,
        ),
      };
    }
  }
}

/**
 * Every file or folder the task names anywhere but at `spot`: what a change
 * there must not take out or write over.
 */
export function namedElsewhere(values: Named, spot: Spot): Set<string> {
  const { inputs, runs, checks } = withValueAt(values, spot, '');
  return new Set(
    [
      ...inputs.map((input) => input.value),
      ...runs.rows.flatMap((run) => Object.values(run.cells)),
      ...checks.flatMap((check) => Object.values(check.submit).flat()),
    ].filter((name) => name !== ''),
  );
}
