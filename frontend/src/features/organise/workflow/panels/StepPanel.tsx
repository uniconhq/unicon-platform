import { useContext, type ReactNode } from 'react';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Checkbox } from '@/ui/Checkbox';
import { Select } from '@/ui/Select';
import { stepInputs, stepOutputs, type BoxDecl } from '../catalogue';
import {
  addLink,
  clearPort,
  removeStep,
  renameStep,
  setUse,
  setValue,
} from '../draft/edit';
import type { Ref, Workflow } from '../model';
import { declared, type SteppedPrimitive } from '../primitives';
import { parseUse } from '../queries';
import { limitsWords, needsWords, portMarks, primitiveTitle } from '../words';
import shared from '../workflow.module.css';
import { CommitField, EditOnly, PanelProblems, Part, RemoveButton } from './fields';
import { Gives, OutcomeWords } from './Gives';
import { Editing, TAKEN, nameProblem, type Change, type PanelProps } from './panel';
import classes from './panels.module.css';
import { PortField, type PortShape } from './PortField';

type Step = Workflow['steps'][number];

/** A linked step's input that a tick sets, not a port row. */
const STOPS_OTHERS = 'stops_others';

function portLine(primitive: SteppedPrimitive, port: string): string | undefined {
  const description = primitive.inputs[port]?.description ?? null;
  const marks = portMarks(primitive, port).map(
    (mark) => `${mark.charAt(0).toUpperCase()}${mark.slice(1)}.`,
  );
  const line = [description, ...marks].filter((part) => part !== null).join(' ');
  return line === '' ? undefined : line;
}

/** What the step runs: its name, the ref the step holds and what it does. */
function Runs({
  title,
  use,
  children,
}: {
  title: string;
  use: string;
  children: ReactNode;
}) {
  return (
    <div className={shared.stack}>
      <BodyText size="sm">
        <strong>{title}</strong> <span className={shared.ref}>{use}</span>
      </BodyText>
      {children}
    </div>
  );
}

function RunsPrimitive({ primitive }: { primitive: SteppedPrimitive }) {
  return (
    <Runs title={primitiveTitle(primitive)} use={primitive.ref}>
      {primitive.description !== null && (
        <BodyText size="sm" tone="secondary">
          {primitive.description}
        </BodyText>
      )}
    </Runs>
  );
}

function RunsWorkflow({
  step,
  box,
  reading,
}: {
  step: Step;
  box: BoxDecl | undefined;
  reading: boolean;
}) {
  const use = parseUse(step.use);
  if (use === null)
    return (
      <BodyText size="sm">
        {step.use} is not a primitive or a workflow Unicon has now. Choose another
        version, or remove the step.
      </BodyText>
    );
  if (box === undefined)
    return reading ? (
      <BodyText size="sm" tone="secondary">
        Reading {step.use}…
      </BodyText>
    ) : (
      <BodyText size="sm">
        Unicon cannot run {step.use} as a step: it is not a workflow you can read.
        Choose another, or remove the step.
      </BodyText>
    );
  const needs = needsWords(
    box.inputs.map((input) => input.name),
    box.outputs.map((output) => output.name),
  );
  return (
    <Runs title={`${use.owner}/${use.name}`} use={step.use}>
      <BodyText size="sm" tone="secondary">
        A workflow run as one step{needs === '' ? '.' : `: it ${needs}.`}
      </BodyText>
      {box.description !== null && (
        <BodyText size="sm" tone="secondary">
          <span className={classes.described}>{box.description}</span>
        </BodyText>
      )}
    </Runs>
  );
}

function NewerVersion({
  use,
  newer,
  onMove,
}: {
  use: string;
  newer: string;
  onMove: (use: string) => void;
}) {
  return (
    <div className={shared.stack}>
      <BodyText size="sm">{newer} is out.</BodyText>
      <EditOnly>
        <div>
          <Button
            size="xs"
            variant="secondary"
            onClick={() => onMove(use.replace(/@[^@]*$/, `@${newer}`))}
          >
            Move to it
          </Button>
        </div>
      </EditOnly>
    </div>
  );
}

/** Whether the tick is shown: kept after a step's links go, so it can be unticked. */
function hasStop(step: Step): boolean {
  return step.linked === true || STOPS_OTHERS in step.with;
}

function LinkedSteps({
  workflow,
  step,
  index,
  change,
  onLink,
}: {
  workflow: Workflow;
  step: Step;
  index: number;
  change: Change;
  /** Opens the link at its place in `links:`. */
  onLink: (index: number) => void;
}) {
  const editing = useContext(Editing);
  const links = workflow.links.flatMap((link, at) =>
    link !== null && (link.from === step.id || link.to === step.id)
      ? [{ at, other: link.from === step.id ? link.to : link.from }]
      : [],
  );
  const unlinked = workflow.steps.filter(
    (other) =>
      other.id !== '' &&
      other.id !== step.id &&
      !links.some((link) => link.other === other.id),
  );
  const stops = step.with[STOPS_OTHERS];
  if (!editing && links.length === 0) return null;
  return (
    <>
      <Part>Linked steps</Part>
      <BodyText size="sm" tone="secondary">
        Linked steps run at the same time and talk through pipes.
      </BodyText>
      {links.map((link) =>
        editing ? (
          <div key={link.at}>
            <Button size="xs" variant="secondary" onClick={() => onLink(link.at)}>
              The link with {link.other}
            </Button>
          </div>
        ) : (
          <BodyText key={link.at} size="sm">
            Linked with {link.other}
          </BodyText>
        ),
      )}
      {hasStop(step) && (
        <Checkbox
          label="Stop the others when this ends"
          checked={stops?.kind === 'literal' && stops.value === true}
          onChange={(checked) =>
            change((values) =>
              checked
                ? setValue(values, index, STOPS_OTHERS, true)
                : clearPort(values, index, STOPS_OTHERS),
            )
          }
        />
      )}
      {unlinked.length > 0 && (
        <EditOnly>
          <Select
            label="Link it with"
            value=""
            placeholder="Another step"
            options={unlinked.map((other) => ({ value: other.id, label: other.id }))}
            onChange={(other) => {
              if (other !== '') change((values) => addLink(values, step.id, other));
            }}
          />
        </EditOnly>
      )}
    </>
  );
}

/** What the author never acts on, said once in plain words for whoever wants it. */
function Details({
  primitive,
  step,
  workflow,
}: {
  primitive: SteppedPrimitive;
  step: Step;
  workflow: Workflow;
}) {
  const outcome = Object.values(primitive.outputs).find((port) => port.reserved);
  const limits = limitsWords(primitive, step, workflow);
  return (
    <details className={classes.details}>
      <summary>Details</summary>
      <ul className={classes.detailList}>
        <li>
          Primitive <code>{primitive.ref}</code>
        </li>
        {outcome?.outcomes && (
          <li>
            Outcome it reports
            {outcome.description === null ? '' : `: ${outcome.description}`}
            <OutcomeWords outcomes={outcome.outcomes} label="Outcomes it reports" />
          </li>
        )}
        {limits !== null && (
          <li>
            {limits.gets} {limits.whose}
          </li>
        )}
      </ul>
    </details>
  );
}

export function StepPanel({
  workflow,
  catalogue,
  pins,
  change,
  select,
  index,
  reading,
  fitting,
  onOpen,
}: PanelProps & {
  index: number;
  reading: boolean;
  fitting: (port: string) => Ref[];
  /** Opens the inside of the workflow it runs. */
  onOpen: () => void;
}) {
  const step = workflow.steps[index];
  if (step === undefined) return null;
  const primitive = declared(catalogue.primitives, step);
  const box = primitive === null ? catalogue.boxes.get(step.use) : undefined;
  const newer = box?.newer ?? null;
  const shapes: PortShape[] = (stepInputs(catalogue, step) ?? [])
    .filter((input) => !(hasStop(step) && input.name === STOPS_OTHERS))
    .map((input) => ({
      ...input,
      line: primitive === null ? undefined : portLine(primitive, input.name),
    }));
  const outputs = stepOutputs(catalogue, step).map((output) => ({
    ...output,
    description: primitive?.outputs[output.name]?.description ?? null,
  }));
  const ports = new Set([
    ...Object.keys(step.with),
    ...shapes.map((shape) => shape.name),
  ]);
  return (
    <section className={classes.panel} aria-label={`The step ${step.id}`}>
      <CommitField
        label="Key"
        value={step.id}
        apply={(id) => {
          if (workflow.steps.some((other, at) => at !== index && other.id === id))
            return TAKEN;
          const problem = nameProblem('step', id);
          if (problem === null) change((values) => renameStep(values, index, id));
          return problem;
        }}
      />
      {primitive !== null ? (
        <RunsPrimitive primitive={primitive} />
      ) : (
        <RunsWorkflow step={step} box={box} reading={reading} />
      )}
      <PanelProblems
        label="Problems with this step"
        problems={[
          ...(pins.steps.get(index) ?? []),
          ...[...ports].flatMap(
            (port) => pins.ports.get(`${String(index)}.${port}`) ?? [],
          ),
        ]}
      />
      {newer !== null && (
        <NewerVersion
          use={step.use}
          newer={newer}
          onMove={(use) => change((values) => setUse(values, index, use))}
        />
      )}
      {box !== undefined && (
        <EditOnly>
          <div>
            <Button
              size="xs"
              variant="secondary"
              onClick={onOpen}
              label={`Open ${step.id}`}
            >
              Open
            </Button>
          </div>
        </EditOnly>
      )}
      {shapes.length > 0 && <Part>What it takes</Part>}
      {shapes.map((shape) => (
        <PortField
          key={shape.name}
          workflow={workflow}
          index={index}
          shape={shape}
          fitting={fitting(shape.name)}
          change={change}
        />
      ))}
      {outputs.length > 0 && (
        <>
          <Part>What it gives</Part>
          <Gives outputs={outputs} />
        </>
      )}
      {primitive !== null && (
        <>
          <LinkedSteps
            workflow={workflow}
            step={step}
            index={index}
            change={change}
            onLink={(at) => select({ kind: 'link', index: at })}
          />
          <Details primitive={primitive} step={step} workflow={workflow} />
        </>
      )}
      <RemoveButton
        onClick={() => {
          change((values) => removeStep(values, index));
          select(null);
        }}
      >
        Remove the step {step.id}
      </RemoveButton>
    </section>
  );
}
