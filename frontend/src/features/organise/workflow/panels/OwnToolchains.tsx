import { useState } from 'react';
import type { DefinitionProblem } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Stack } from '@/ui/layout';
import { Toolchains } from '../../shared/Toolchains';
import { DraftGuard } from './DraftGuard';
import {
  environmentOf,
  readToolchains,
  toolchainProblems,
} from '../../shared/toolchain-values';

const written = (environment: unknown) =>
  JSON.stringify(environmentOf(readToolchains(environment)) ?? null);

/**
 * The workflow's `environment`: the packages its own programs use, which a
 * task's contestant does not get. Applied as a field is left, so undo takes a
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
  // Two rows for one language are one in the environment, so a second counts too.
  const typed = held.length > 0 || written(environmentOf(rows)) !== said;
  return (
    <section aria-label="Toolchains">
      <Stack gap="sm">
        <BodyText size="sm" tone="secondary">
          Toolchains for the workflow&apos;s own programs: the version each language is
          run with and the packages it installs. A task&apos;s contestant does not get
          them.
        </BodyText>
        <DraftGuard dirty={typed} />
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
