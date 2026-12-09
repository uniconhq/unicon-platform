import { useState } from 'react';
import type { DefinitionProblem } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { Stack } from '@/ui/layout';
import { Toolchains } from '../forms/Toolchains';
import {
  environmentOf,
  readToolchains,
  toolchainProblems,
} from '../forms/toolchain-values';

const written = (environment: unknown) =>
  JSON.stringify(environmentOf(readToolchains(environment)) ?? null);

/**
 * The workflow's `environment`: the packages its own programs use, which a
 * task's entrant does not get. Applied as a field is left, so undo takes a
 * whole field back at once.
 */
export function OwnToolchains({
  value,
  problems,
  apply,
}: {
  value: unknown;
  problems: readonly DefinitionProblem[];
  apply: (environment: Record<string, unknown> | undefined) => void;
}) {
  const said = written(value);
  const [rows, setRows] = useState(() => readToolchains(value));
  const [shown, setShown] = useState(said);
  if (shown !== said) {
    setShown(said);
    // Rows that already say this keep their keys, so focus stays put.
    if (written(environmentOf(rows)) !== said) setRows(readToolchains(value));
  }
  const held = toolchainProblems(rows);
  return (
    <section aria-label="Toolchains">
      <Stack gap="sm">
        <BodyText size="sm" tone="secondary">
          Toolchains for the workflow&apos;s own programs: the version each language is
          run with and the packages it installs. A task&apos;s entrant does not get
          them.
        </BodyText>
        {held.map((problem) => (
          <BodyText key={problem}>{problem}</BodyText>
        ))}
        <Toolchains
          toolchains={rows}
          errors={problems}
          onChange={setRows}
          onCommit={(next) => {
            const environment = environmentOf(next);
            if (
              toolchainProblems(next).length === 0 &&
              JSON.stringify(environment ?? null) !== said
            )
              apply(environment);
          }}
        />
      </Stack>
    </section>
  );
}
