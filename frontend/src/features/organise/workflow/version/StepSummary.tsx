import { BodyText } from '@/ui/BodyText';
import { stepOutputs, type Catalogue } from '../catalogue';
import { refsOf, type WithValue, type Workflow } from '../model';
import { Gives } from '../panels/Gives';
import { refWords } from '../words';
import { Part } from '../panels/fields';
import classes from '../panels/panels.module.css';
import shared from '../workflow.module.css';

function givenWords(value: WithValue): string {
  if (value.kind === 'wire') return refWords(value.ref);
  if (value.kind === 'literal') return String(value.value);
  if (value.kind === 'invalid') return JSON.stringify(value.raw);
  const read = refsOf(value).map(refWords);
  return read.length === 0 ? 'several values' : read.join(', ');
}

/**
 * A step of a workflow opened from the one being edited, read only. It is
 * changed in that workflow, which is then moved to its new version.
 */
export function StepSummary({
  workflow,
  index,
  catalogue,
}: {
  workflow: Workflow;
  index: number;
  catalogue: Catalogue;
}) {
  const step = workflow.steps[index];
  if (step === undefined) return null;
  const outputs = stepOutputs(catalogue, step);
  const given = Object.entries(step.with);
  return (
    <section className={classes.panel} aria-label={`The step ${step.id}`}>
      <BodyText size="sm">
        <span className={shared.ref}>{step.use}</span>
      </BodyText>
      <BodyText size="sm" tone="secondary">
        Read only. Change it in the workflow that holds it, then move that workflow’s
        step to its new version.
      </BodyText>
      <Part>What it takes</Part>
      {given.length === 0 ? (
        <BodyText size="sm">Nothing yet</BodyText>
      ) : (
        <ul className={classes.outputs} aria-label="What it takes">
          {given.map(([port, value]) => (
            <li key={port}>
              <strong>{port}</strong> {givenWords(value)}
            </li>
          ))}
        </ul>
      )}
      {outputs.length > 0 && (
        <>
          <Part>What it gives</Part>
          <Gives outputs={outputs} />
        </>
      )}
    </section>
  );
}
