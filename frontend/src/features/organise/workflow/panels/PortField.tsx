import { useState } from 'react';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Select } from '@/ui/Select';
import { Stack } from '@/ui/layout';
import { numberValue } from '../../shared/values';
import { clearPort, setValue, unwire, wire } from '../draft/edit';
import {
  refsOf,
  sameRef,
  wholeRef,
  refText,
  type Ref,
  type WithValue,
  type Workflow,
} from '../model';
import type { StepInput } from '../catalogue';
import { loopRefusal } from '../draft/rules';
import { refWords } from '../words';
import classes from './panels.module.css';
import shared from '../workflow.module.css';
import { CommitField, EditOnly } from './fields';
import { type Change } from './panel';

const SCALARS = ['text', 'number', 'boolean', 'enum'];

/** A port's choice of a value written in the drawer, which no reference is written as. */
const FIXED = 'fixed';

export type PortShape = StepInput & { line: string | undefined };

type PortProps = {
  workflow: Workflow;
  index: number;
  shape: PortShape;
  /** The sources it may be wired from. */
  fitting: Ref[];
  change: Change;
};

/** A value as it is written in the file. */
function written(value: Exclude<WithValue, { kind: 'wire' | 'mapping' | 'list' }>) {
  return value.kind === 'literal' ? String(value.value) : JSON.stringify(value.raw);
}

function PortValue({ workflow, index, shape, change }: Omit<PortProps, 'fitting'>) {
  const port = shape.name;
  const value = workflow.steps[index]?.with[port];
  const label = `Value of ${port}`;
  const current =
    value?.kind === 'literal' || value?.kind === 'invalid' ? written(value) : '';
  // Written as given, but for a loop; the check says what else is wrong.
  const apply = (raw: string | number | boolean | undefined): string | null => {
    if (raw === undefined || raw === '') {
      change((values) => clearPort(values, index, port));
      return null;
    }
    const whole = typeof raw === 'string' ? wholeRef(raw) : null;
    if (whole === null) {
      change((values) => setValue(values, index, port, raw));
      return null;
    }
    const loop = loopRefusal(workflow, index, whole);
    if (loop === null) change((values) => wire(values, index, port, whole, shape.many));
    return loop;
  };
  if (shape.type === 'boolean')
    return (
      <Select
        label={label}
        value={current}
        placeholder="No value"
        options={[
          { value: 'true', label: 'true' },
          { value: 'false', label: 'false' },
        ]}
        onChange={(chosen) => apply(chosen === '' ? undefined : chosen === 'true')}
      />
    );
  if (shape.type === 'enum')
    return (
      <Select
        label={label}
        value={current}
        placeholder="No value"
        options={(shape.options ?? []).map((option) => ({
          value: option,
          label: option,
        }))}
        onChange={(chosen) => apply(chosen === '' ? undefined : chosen)}
      />
    );
  return (
    <CommitField
      label={label}
      value={current}
      apply={(text) => apply(shape.type === 'number' ? numberValue(text) : text)}
    />
  );
}

/** The wires into a port that takes several, or null when what it holds is not all wires. */
function wiresInto(shape: PortShape, value: WithValue | undefined): Ref[] | null {
  if (!shape.many) return null;
  if (value === undefined) return [];
  return value.kind === 'list' && value.items.every((item) => item.kind === 'wire')
    ? refsOf(value)
    : null;
}

/**
 * Why the drawer cannot edit what a port is given: several values, as a
 * mapping of files, or a value written on a file port. Null when it can.
 */
function lockedWords(shape: PortShape, value: WithValue | undefined): string | null {
  if (value === undefined || value.kind === 'wire') return null;
  if (value.kind === 'mapping' || value.kind === 'list') {
    const read = refsOf(value).map(refWords);
    return `takes several values${read.length > 0 ? `: ${read.join(', ')}` : ''}.`;
  }
  return SCALARS.includes(shape.type)
    ? null
    : `is given ${written(value)}, which is not a ${shape.type}.`;
}

/** What a step's port is given, to change. */
export function PortField(given: PortProps) {
  const { workflow, index, shape, fitting, change } = given;
  const port = shape.name;
  const value = workflow.steps[index]?.with[port];
  const label = `${port}${shape.optional ? ' (optional)' : ''}`;
  const wires = wiresInto(shape, value);
  if (wires !== null)
    return (
      <SeveralWires
        port={port}
        label={label}
        line={shape.line}
        wires={wires}
        fitting={fitting}
        add={(ref) => change((values) => wire(values, index, port, ref, true))}
        remove={(ref) => change((values) => unwire(values, index, port, ref))}
      />
    );
  const locked = lockedWords(shape, value);
  if (locked === null) return <OneSource {...given} label={label} />;
  return (
    <Stack gap={4}>
      <PortLine label={label} said={locked} line={shape.line} />
      <EditOnly>
        <div>
          <Button
            size="xs"
            variant="secondary"
            onClick={() => change((values) => clearPort(values, index, port))}
          >
            Clear {port}
          </Button>
        </div>
      </EditOnly>
    </Stack>
  );
}

/** What is said of a port with no field of its own. */
function PortLine({
  label,
  said,
  line,
}: {
  label: string;
  said: string;
  line: string | undefined;
}) {
  return (
    <>
      <BodyText size="sm">
        <strong>{label}</strong> {said}
      </BodyText>
      {line !== undefined && (
        <BodyText size="sm" tone="secondary">
          {line}
        </BodyText>
      )}
    </>
  );
}

/** One wire, or a value written here. */
function OneSource({
  workflow,
  index,
  shape,
  fitting,
  change,
  label,
}: PortProps & { label: string }) {
  const [writing, setWriting] = useState(false);
  const port = shape.name;
  const value = workflow.steps[index]?.with[port];
  const plain = SCALARS.includes(shape.type);
  const wired = value?.kind === 'wire' ? value.ref : null;
  // A wire the rules now refuse is still shown, so the Select says what it is.
  const offered =
    wired === null || fitting.some((ref) => sameRef(ref, wired))
      ? fitting
      : [...fitting, wired];
  const valued = plain && wired === null && (value !== undefined || writing);
  return (
    <div className={shared.stack}>
      <Select
        label={label}
        value={wired !== null ? refText(wired) : valued ? FIXED : ''}
        placeholder="Nothing yet"
        description={shape.line}
        options={[
          ...(plain ? [{ value: FIXED, label: 'A fixed value' }] : []),
          ...offered.map((ref) => ({ value: refText(ref), label: refWords(ref) })),
        ]}
        onChange={(chosen) => {
          setWriting(chosen === FIXED);
          const ref = offered.find((found) => refText(found) === chosen);
          if (ref !== undefined)
            change((values) => wire(values, index, port, ref, shape.many));
          else if (value !== undefined && (chosen !== FIXED || wired !== null))
            change((values) => clearPort(values, index, port));
        }}
      />
      {valued && (
        <PortValue workflow={workflow} index={index} shape={shape} change={change} />
      )}
    </div>
  );
}

function SeveralWires({
  port,
  label,
  line,
  wires,
  fitting,
  add,
  remove,
}: {
  port: string;
  label: string;
  line: string | undefined;
  wires: Ref[];
  fitting: Ref[];
  add: (ref: Ref) => void;
  remove: (ref: Ref) => void;
}) {
  const free = fitting.filter((ref) => !wires.some((each) => sameRef(each, ref)));
  return (
    <Stack gap={4}>
      <PortLine
        label={label}
        said={wires.length === 0 ? 'is wired from nothing yet.' : 'is wired from:'}
        line={line}
      />
      {wires.length > 0 && (
        <ul className={classes.wireList} aria-label={`The wires into ${port}`}>
          {wires.map((ref) => (
            <li key={refText(ref)}>
              <BodyText size="sm">{refWords(ref)}</BodyText>
              <EditOnly>
                <Button
                  size="xs"
                  variant="secondary"
                  label={`Remove the wire from ${refWords(ref)}`}
                  onClick={() => remove(ref)}
                >
                  Remove
                </Button>
              </EditOnly>
            </li>
          ))}
        </ul>
      )}
      <EditOnly>
        <Select
          label={`Add a source to ${port}`}
          value=""
          placeholder="Choose a source to add"
          options={free.map((ref) => ({ value: refText(ref), label: refWords(ref) }))}
          onChange={(chosen) => {
            const ref = free.find((found) => refText(found) === chosen);
            if (ref !== undefined) add(ref);
          }}
        />
      </EditOnly>
    </Stack>
  );
}
