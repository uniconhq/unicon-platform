import type { Colour } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { Group } from '@/ui/layout';
import { StatusBadge } from '@/ui/StatusBadge';
import type { StepOutput } from './boxes';
import classes from './workflows.module.css';

/** An outcome's words, each in its colour. */
export function OutcomeWords({
  outcomes,
  label,
}: {
  outcomes: Record<string, Colour>;
  label: string;
}) {
  return (
    <Group gap={4} aria-label={label}>
      {Object.entries(outcomes).map(([word, colour]) => (
        <StatusBadge key={word} outcome={{ word, colour }} />
      ))}
    </Group>
  );
}

/** What a step gives: each output by name and type, an outcome with its words. */
export function Gives({
  outputs,
}: {
  outputs: (StepOutput & { description?: string | null })[];
}) {
  return (
    <ul className={classes.outputs} aria-label="What it gives">
      {outputs.map((output) => (
        <li key={output.name}>
          <strong>{output.name}</strong>{' '}
          <span className={classes.ref}>{output.type}</span>
          {output.description != null && (
            <BodyText size="sm" tone="secondary">
              {output.description}
            </BodyText>
          )}
          {output.outcomes !== null && (
            <OutcomeWords
              outcomes={output.outcomes}
              label={`Words of ${output.name}`}
            />
          )}
        </li>
      ))}
    </ul>
  );
}
