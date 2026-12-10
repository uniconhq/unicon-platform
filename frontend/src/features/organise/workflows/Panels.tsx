import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import type { Pipe } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Checkbox } from '@/ui/Checkbox';
import { FileDrop } from '@/ui/FileDrop';
import { RadioGroup } from '@/ui/RadioGroup';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { Stack } from '@/ui/layout';
import {
  addLink,
  clearPort,
  entryFields,
  fileToInput,
  freeName,
  idOfPath,
  inputToFile,
  moveFile,
  sharedNames,
  removeEntry,
  removeInput,
  removeStep,
  renameEntry,
  renameInput,
  renameStep,
  setEntry,
  setInput,
  setLink,
  setUse,
  setValue,
  unwire,
  wire,
  type EntryFields,
  type InputFields,
} from './edit';
import type { Values } from '../forms/values';
import { formatUse, parseUse, type BoxDecl } from './boxes';
import { BoxFiles, UploadProgress } from './Files';
import { Gives, OutcomeWords } from './Gives';
import { useStagedUpload, type Staging } from './staged-upload';
import {
  VALUE_TYPES,
  refLabel,
  refsOf,
  sameRef,
  wholeRef,
  refText,
  type Ref,
  type InputDecl,
  type OutputEntry,
  type Workflow,
} from './model';
import type { Pinned } from './pins';
import { declared, type PrimitiveInfo, type SteppedPrimitive } from './primitives';
import {
  loopRefusal,
  stepInputs,
  stepOutputs,
  outputType,
  outputSources,
  type StepInput,
} from './rules';
import {
  fileType,
  limitsWords,
  needsWords,
  portMarks,
  primitiveTitle,
  refWords,
  typeWords,
} from './words';
import classes from './workflows.module.css';

/**
 * What the drawer holds for the box selected (M37): a step, with how often
 * it runs, its name, its primitive's version, a value for each port without
 * a wire and what each port is for (#436), what the author never acts on
 * under Details; the inputs, each offering exactly what the format allows it
 * and what the task's form names it (#434); and the outputs, each with what
 * pages call it and its unit. Every change is handed up as an edit of the
 * draft's values.
 */

type Change = (edit: (values: Values) => Values) => void;

const SCALARS = ['text', 'number', 'boolean', 'enum'];
/** A linked step's input that a tick sets, not a port row. */
const STOPS_OTHERS = 'stops_others';
/** A port's choice of a value written in the drawer, which no reference is written as. */
const FIXED = 'fixed';

/** Whether the panels change the file, or show a version, which nothing changes. */
const Editing = createContext(true);

/** What only changes the file, such as Remove, left out of a version's panel. */
function EditOnly({ children }: { children: ReactNode }) {
  return useContext(Editing) ? children : null;
}

/**
 * A panel as a version's page shows it: what the editor's drawer shows,
 * every field locked, and what only changes the file left out.
 */
export function LockedPanel({ children }: { children: ReactNode }) {
  return (
    <Editing.Provider value={false}>
      <fieldset disabled className={classes.locked}>
        {children}
      </fieldset>
    </Editing.Provider>
  );
}

/** A rename to a name already taken, which would leave the draft unreadable. */
const TAKEN = 'Another one already has that name. Choose another.';

/** A field that applies its text when it is left or Enter is pressed, refusing with a reason. */
function CommitField({
  label,
  value,
  apply,
  description,
  placeholder,
}: {
  label: string;
  value: string;
  /** Applies the text, or says why it cannot. */
  apply: (text: string) => string | null;
  description?: string;
  placeholder?: string;
}) {
  const [text, setText] = useState(value);
  const [shown, setShown] = useState(value);
  const [problem, setProblem] = useState<string | null>(null);
  if (shown !== value) {
    setShown(value);
    setText(value);
    setProblem(null);
  }
  return (
    <TextInput
      label={label}
      value={text}
      description={description}
      placeholder={placeholder}
      error={problem ?? undefined}
      onChange={setText}
      onCommit={() => {
        if (text === value) return;
        setProblem(apply(text));
      }}
    />
  );
}

/** A value typed into a field: a number for a number port when it reads as one. */
function typed(text: string, type: string): string | number {
  const number = text.trim() === '' ? Number.NaN : Number(text);
  return type === 'number' && Number.isFinite(number) ? number : text;
}

/** A small heading inside the drawer, over a part of what it holds. */
function Part({ children }: { children: string }) {
  return <h3 className={classes.part}>{children}</h3>;
}

/** What a port is for: the primitive's sentence (#436), then what it does, in words. */
function portLine(primitive: SteppedPrimitive, port: string): string | undefined {
  const description = primitive.inputs[port]?.description ?? null;
  const marks = portMarks(primitive, port).map(
    (mark) => `${mark.charAt(0).toUpperCase()}${mark.slice(1)}.`,
  );
  const line = [description, ...marks].filter((part) => part !== null).join(' ');
  return line === '' ? undefined : line;
}

/** What one of a step's ports takes, from its primitive or the workflow it runs. */
type PortShape = StepInput & { line: string | undefined };

/** A value written for a port that takes a plain value: text, a number, true or false, or one of a list. */
function PortValue({
  workflow,
  index,
  shape,
  change,
}: {
  workflow: Workflow;
  index: number;
  shape: PortShape;
  change: Change;
}) {
  const port = shape.name;
  const value = workflow.steps[index]?.with[port];
  const label = `Value of ${port}`;
  const current =
    value === undefined
      ? ''
      : value.kind === 'literal'
        ? String(value.value)
        : value.kind === 'invalid'
          ? JSON.stringify(value.raw)
          : '';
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
      apply={(typedText) => apply(typed(typedText, shape.type))}
    />
  );
}

/**
 * One of a step's ports: one choice of where its value comes from, offering
 * only the sources that fit, and for a port that takes a plain value, a fixed
 * value, whose field shows once it is chosen. A port that takes several
 * values lists each wire, each with its own remove, and a choice that adds
 * one more. A value the drawer cannot edit, several values as a mapping of
 * files, or a value written on a file port, is said here and can be
 * cleared; its parts are changed in the file.
 */
function PortRow({
  workflow,
  index,
  shape,
  fitting,
  change,
}: {
  workflow: Workflow;
  index: number;
  shape: PortShape;
  /** The sources the port may be wired from. */
  fitting: Ref[];
  change: Change;
}) {
  const [writing, setWriting] = useState(false);
  const port = shape.name;
  const value = workflow.steps[index]?.with[port];
  const label = `${port}${shape.optional ? ' (optional)' : ''}`;
  const plain = SCALARS.includes(shape.type);
  const wires = !shape.many
    ? null
    : value === undefined
      ? []
      : value.kind === 'list' && value.items.every((item) => item.kind === 'wire')
        ? refsOf(value)
        : null;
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
  const fixed =
    value?.kind === 'mapping' || value?.kind === 'list'
      ? (() => {
          const read = refsOf(value).map(refWords);
          return `takes several values${read.length > 0 ? `: ${read.join(', ')}` : ''}.`;
        })()
      : value !== undefined && value.kind !== 'wire' && !plain
        ? `is given ${
            value.kind === 'literal' ? String(value.value) : JSON.stringify(value.raw)
          }, which is not a ${shape.type}.`
        : null;
  if (fixed !== null) {
    return (
      <Stack gap={4}>
        <BodyText size="sm">
          <strong>{label}</strong> {fixed}
        </BodyText>
        {shape.line !== undefined && (
          <BodyText size="sm" tone="secondary">
            {shape.line}
          </BodyText>
        )}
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
  const wired = value?.kind === 'wire' ? value.ref : null;
  // A wire the rules now refuse is still shown, so the Select says what it is.
  const offered =
    wired === null || fitting.some((ref) => sameRef(ref, wired))
      ? fitting
      : [...fitting, wired];
  const valued = plain && wired === null && (value !== undefined || writing);
  return (
    <div className={classes.stack}>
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

/** The wires into a port that takes several values, each with its remove, and a choice that adds one. */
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
      <BodyText size="sm">
        <strong>{label}</strong>{' '}
        {wires.length === 0 ? 'is wired from nothing yet.' : 'is wired from:'}
      </BodyText>
      {line !== undefined && (
        <BodyText size="sm" tone="secondary">
          {line}
        </BodyText>
      )}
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

/**
 * What the author never acts on, said once in plain words for whoever wants
 * it: the primitive, the outcomes it reports, and what it gets each time it
 * runs and whose limits those are (M56).
 */
function Details({
  primitive,
  step,
  workflow,
}: {
  primitive: SteppedPrimitive;
  step: Workflow['steps'][number];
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
        {outcome?.outcomes != null && (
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

/**
 * A step in the order the drawer shows it: its name; what it runs; that a
 * newer version of the workflow it runs is out, and Open to see inside;
 * where each port is wired from; what it gives; then its version, Details
 * and Remove.
 */
export function StepPanel({
  workflow,
  primitives,
  boxes,
  reading,
  pinned,
  index,
  fitting,
  change,
  onRemoved,
  onZoom,
  onLink,
}: {
  workflow: Workflow;
  primitives: Map<string, PrimitiveInfo>;
  /** The run workflows' boxes, by the reference a step uses. */
  boxes: ReadonlyMap<string, BoxDecl>;
  /** Whether a workflow's box is still being read. */
  reading: boolean;
  pinned: Pinned;
  index: number;
  /** The sources the port `port` may be wired from, as the graph's wires are checked. */
  fitting: (port: string) => Ref[];
  change: Change;
  onRemoved: () => void;
  /** Shows the inside of the workflow the step runs. */
  onZoom: () => void;
  /** Opens the link at its place in `links:`. */
  onLink: (index: number) => void;
}) {
  const editing = useContext(Editing);
  const step = workflow.steps[index];
  if (step === undefined) return null;
  const primitive = declared(primitives, step);
  const use = primitive === null ? parseUse(step.use) : null;
  const box = primitive === null ? boxes.get(step.use) : undefined;
  const newer = box?.newer ?? null;
  // Kept after its links go, so it can be unticked.
  const stops = step.linked === true || STOPS_OTHERS in step.with;
  const shapes: PortShape[] = (stepInputs(primitives, boxes, step) ?? [])
    .filter((input) => !(stops && input.name === STOPS_OTHERS))
    .map((input) => ({
      ...input,
      line: primitive === null ? undefined : portLine(primitive, input.name),
    }));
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
  const outputs = stepOutputs(primitives, boxes, step).map((output) => ({
    ...output,
    description: primitive?.outputs[output.name]?.description ?? null,
  }));
  const newerRef =
    use === null || newer === null ? null : formatUse({ ...use, version: newer });
  const problems = [
    ...(pinned.steps.get(index) ?? []),
    ...[
      ...new Set([...Object.keys(step.with), ...shapes.map((shape) => shape.name)]),
    ].flatMap((port) => pinned.ports.get(`${String(index)}.${port}`) ?? []),
  ];
  return (
    <section className={classes.panel} aria-label={`The step ${step.id}`}>
      <CommitField
        label="Key"
        value={step.id}
        apply={(id) => {
          if (workflow.steps.some((other, at) => at !== index && other.id === id))
            return TAKEN;
          change((values) => renameStep(values, index, id));
          return null;
        }}
      />
      {primitive !== null ? (
        <div className={classes.stack}>
          <BodyText size="sm">
            <strong>{primitiveTitle(primitive)}</strong>{' '}
            <span className={classes.ref}>{primitive.ref}</span>
          </BodyText>
          {primitive.description !== null && (
            <BodyText size="sm" tone="secondary">
              {primitive.description}
            </BodyText>
          )}
        </div>
      ) : use !== null && box !== undefined ? (
        <div className={classes.stack}>
          <BodyText size="sm">
            <strong>
              {use.owner}/{use.name}
            </strong>{' '}
            <span className={classes.ref}>{step.use}</span>
          </BodyText>
          <BodyText size="sm" tone="secondary">
            A workflow run as one step
            {shapes.length + outputs.length > 0
              ? `: it ${needsWords(
                  shapes.map((shape) => shape.name),
                  outputs.map((output) => output.name),
                )}.`
              : '.'}
          </BodyText>
          {box.description !== null && (
            <BodyText size="sm" tone="secondary">
              <span className={classes.said}>{box.description}</span>
            </BodyText>
          )}
        </div>
      ) : use !== null && reading ? (
        <BodyText size="sm" tone="secondary">
          Reading {step.use}…
        </BodyText>
      ) : use !== null ? (
        <BodyText size="sm">
          Unicon cannot run {step.use} as a step: it is not a workflow you can read, or
          it is a test workflow, which is not run as a box. Choose another, or remove
          the step.
        </BodyText>
      ) : (
        <BodyText size="sm">
          {step.use} is not a primitive or a workflow Unicon has now. Choose another
          version, or remove the step.
        </BodyText>
      )}
      {problems.length > 0 && (
        <ul className={classes.problems} aria-label="Problems with this step">
          {problems.map((problem) => (
            <li key={`${problem.path.join('.')} ${problem.message}`}>
              {problem.message}
            </li>
          ))}
        </ul>
      )}
      {newer !== null && newerRef !== null && (
        <div className={classes.stack}>
          <BodyText size="sm">{newer} is out.</BodyText>
          <EditOnly>
            <div>
              <Button
                size="xs"
                variant="secondary"
                onClick={() => change((values) => setUse(values, index, newerRef))}
              >
                Move to it
              </Button>
            </div>
          </EditOnly>
        </div>
      )}
      {box !== undefined && (
        <EditOnly>
          <div>
            <Button
              size="xs"
              variant="secondary"
              onClick={onZoom}
              label={`Open ${step.id}`}
            >
              Open
            </Button>
          </div>
        </EditOnly>
      )}
      {shapes.length > 0 && (
        <>
          <Part>What it takes</Part>
          {shapes.map((shape) => (
            <PortRow
              key={shape.name}
              workflow={workflow}
              index={index}
              shape={shape}
              fitting={fitting(shape.name)}
              change={change}
            />
          ))}
        </>
      )}
      {outputs.length > 0 && (
        <>
          <Part>What it gives</Part>
          <Gives outputs={outputs} />
        </>
      )}
      {primitive !== null && (editing || links.length > 0) && (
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
          {stops && (
            <Checkbox
              label="Stop the others when this ends"
              checked={
                step.with[STOPS_OTHERS]?.kind === 'literal' &&
                step.with[STOPS_OTHERS].value === true
              }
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
                options={unlinked.map((other) => ({
                  value: other.id,
                  label: other.id,
                }))}
                onChange={(other) => {
                  if (other !== '') change((values) => addLink(values, step.id, other));
                }}
              />
            </EditOnly>
          )}
        </>
      )}
      {primitive !== null && (
        <Details primitive={primitive} step={step} workflow={workflow} />
      )}
      <EditOnly>
        <div>
          <Button
            size="xs"
            variant="danger"
            onClick={() => {
              change((values) => removeStep(values, index));
              onRemoved();
            }}
          >
            Remove the step {step.id}
          </Button>
        </div>
      </EditOnly>
    </section>
  );
}

/**
 * A link between two steps: which way it runs, the pipes it makes as forge
 * names them, and its remove. One not written as a link says only that.
 */
export function LinkPanel({
  workflow,
  index,
  pipes,
  pinned,
  change,
  onRemoved,
}: {
  workflow: Workflow;
  index: number;
  /** Every pipe the workflow's links make, from the last check. */
  pipes: readonly Pipe[];
  pinned: Pinned;
  change: Change;
  onRemoved: () => void;
}) {
  const link = workflow.links[index];
  if (link === undefined) return null;
  const problems = pinned.links.get(index) ?? [];
  const listed = problems.length > 0 && (
    <ul className={classes.problems} aria-label="Problems with this link">
      {problems.map((problem) => (
        <li key={problem.message}>{problem.message}</li>
      ))}
    </ul>
  );
  const remove = (
    <EditOnly>
      <div>
        <Button
          size="xs"
          variant="danger"
          onClick={() => {
            change((values) => setLink(values, index, null));
            onRemoved();
          }}
        >
          Remove the link
        </Button>
      </div>
    </EditOnly>
  );
  if (link === null)
    return (
      <section className={classes.panel} aria-label="A link">
        <BodyText size="sm">
          This link is not written as a -&gt; b, or a &lt;-&gt; b for both ways.
        </BodyText>
        {listed}
        {remove}
      </section>
    );
  const { from, to } = link;
  const shown = pipes.filter((pipe) => pipe.link === index);
  return (
    <section
      className={classes.panel}
      aria-label={`The link between ${from} and ${to}`}
    >
      <RadioGroup
        label="Which way it runs"
        value={link.both ? 'both' : 'one'}
        options={[
          { value: 'one', label: `${from} to ${to}` },
          { value: 'back', label: `${to} to ${from}` },
          { value: 'both', label: 'Both ways' },
        ]}
        onChange={(chosen) =>
          change((values) =>
            setLink(
              values,
              index,
              chosen === 'back'
                ? { from: to, to: from, both: false }
                : { from, to, both: chosen === 'both' },
            ),
          )
        }
      />
      {listed}
      {shown.length > 0 && (
        <>
          <Part>Pipes</Part>
          <ul className={classes.detailList}>
            {shown.map((pipe) => (
              <li key={pipe.written + pipe.writer}>
                {pipe.writer} writes to <code>{pipe.written}</code>, and {pipe.reader}{' '}
                reads it from <code>{pipe.read}</code>.
              </li>
            ))}
          </ul>
        </>
      )}
      {remove}
    </section>
  );
}

const TYPE_OPTIONS = VALUE_TYPES.map((type) => ({
  value: type,
  label: typeWords(type),
}));

function optionsText(options: string[] | null): string {
  return (options ?? []).join(', ');
}

function optionsOf(text: string): string[] {
  return text
    .split(',')
    .map((option) => option.trim())
    .filter((option) => option !== '');
}

/** A line of text for the task's form: empty leaves it out of the file. */
function formText(text: string): string | null {
  const trimmed = text.trim();
  return trimmed === '' ? null : trimmed;
}

function InputRow({
  workflow,
  input,
  pinned,
  files,
  staging,
  change,
  onRenamed,
  onGiven,
}: {
  workflow: Workflow;
  input: InputDecl;
  pinned: Pinned;
  files: Ref[];
  staging: Staging;
  change: Change;
  onRenamed: (id: string) => void;
  onGiven: (path: string) => void;
}) {
  const [giving, setGiving] = useState(false);
  const isFile = input.type === 'file' || input.type === 'folder';
  const fields: InputFields = {
    type: input.type,
    options: input.options,
    optional: input.optional,
    title: input.title,
    help: input.help,
    unit: input.unit,
  };
  const update = (next: Partial<InputFields>) => {
    const merged = { ...fields, ...next };
    if (merged.type !== 'enum') merged.options = null;
    else if (merged.options === null || merged.options?.length === 0)
      merged.options = ['a', 'b'];
    // A unit goes after a number's title on the task's form, and only there (M54).
    if (merged.type !== 'number') merged.unit = null;
    change((values) => setInput(values, input.id, merged));
  };
  const problems = pinned.inputs.get(input.id) ?? [];
  const readers = workflow.steps.flatMap((step) =>
    Object.entries(step.with)
      .filter(([, value]) =>
        refsOf(value).some((ref) => ref.kind === 'inputs' && ref.name === input.id),
      )
      .map(([port]) => `${step.id}.${port}`),
  );
  return (
    <li className={classes.declaration} aria-label={`The input ${input.id}`}>
      <CommitField
        label="Key"
        value={input.id}
        apply={(id) => {
          if (sharedNames(workflow).some((other) => other !== input.id && other === id))
            return TAKEN;
          change((values) => renameInput(values, input.id, id));
          onRenamed(id);
          return null;
        }}
      />
      <CommitField
        label="Display name (optional)"
        value={input.title ?? ''}
        placeholder={input.id}
        apply={(written) => {
          update({ title: formText(written) });
          return null;
        }}
      />
      {isFile && (
        <Select
          label="Comes from"
          value={giving ? 'workflow' : 'task'}
          options={[
            { value: 'task', label: 'The task, on every run' },
            readers.length === 0
              ? {
                  value: 'workflow',
                  label: `A ${input.type} of this workflow, once a step reads it`,
                  disabled: true,
                }
              : { value: 'workflow', label: `A ${input.type} of this workflow` },
          ]}
          onChange={(chosen) => setGiving(chosen === 'workflow')}
        />
      )}
      {isFile && giving && (
        <GiveFromWorkflow
          id={input.id}
          type={input.type === 'folder' ? 'folder' : 'file'}
          files={files}
          staging={staging}
          onFile={(path) => {
            change((values) => inputToFile(values, input.id, path));
            onGiven(path);
          }}
        />
      )}
      <Select
        label="Type"
        value={input.type}
        options={TYPE_OPTIONS}
        onChange={(type) => update({ type })}
      />
      {input.type === 'enum' && (
        <CommitField
          label="Options"
          description="Separated by commas."
          value={optionsText(input.options)}
          apply={(written) => {
            const options = optionsOf(written);
            if (options.length === 0) return 'List the options to choose from.';
            if (new Set(options).size !== options.length)
              return 'List each option once.';
            update({ options });
            return null;
          }}
        />
      )}
      <Checkbox
        label="Optional"
        checked={input.optional}
        onChange={(optional) => update({ optional })}
      />
      {(input.type === 'number' || input.unit !== null) && (
        // Only a number takes one; another type shows one only to clear it.
        <CommitField
          label="Unit"
          value={input.unit ?? ''}
          placeholder="seconds"
          description={
            input.type === 'number'
              ? undefined
              : 'Only a number takes a unit, so clear this one.'
          }
          apply={(written) => {
            update({ unit: formText(written) });
            return null;
          }}
        />
      )}
      <CommitField
        label="Description (optional)"
        value={input.help ?? ''}
        apply={(written) => {
          update({ help: formText(written) });
          return null;
        }}
      />
      {problems.map((problem) => (
        <p key={problem.message} className={classes.problemText}>
          {problem.message}
        </p>
      ))}
      <Part>Read by</Part>
      <BodyText size="sm">
        {readers.length === 0 ? 'Nothing yet' : readers.join(', ')}
      </BodyText>
      <EditOnly>
        <div>
          <Button
            size="xs"
            variant="danger"
            onClick={() => change((values) => removeInput(values, input.id))}
          >
            Remove the input {input.id}
          </Button>
        </div>
      </EditOnly>
    </li>
  );
}

/**
 * The file of the workflow an input becomes: one already among its files, or
 * a file uploaded here, which waits for Save as the Files drawer's do.
 */
function GiveFromWorkflow({
  id,
  type,
  files,
  staging,
  onFile,
}: {
  id: string;
  type: 'file' | 'folder';
  files: Ref[];
  staging: Staging;
  onFile: (path: string) => void;
}) {
  const { upload, state, error, busy } = useStagedUpload(staging);
  const [taken, setTaken] = useState<string | null>(null);
  // An upload ends later: it becomes the file of the draft as it is then,
  // and of nothing once this choice is gone, its file staged all the same.
  const latest = useRef<((path: string) => void) | null>(onFile);
  useEffect(() => {
    latest.current = onFile;
  });
  useEffect(
    () => () => {
      latest.current = null;
    },
    [],
  );
  const locked = staging.disabled || busy;
  const fitting = files.filter((ref) => fileType(ref.name) === type);
  return (
    <div className={classes.stack}>
      <BodyText size="sm" tone="secondary">
        Tasks no longer give it. Every step that reads {id} reads this {type} instead,
        saved with the workflow and the same on every run.
      </BodyText>
      <Select
        label={`The ${type}`}
        value=""
        placeholder={fitting.length === 0 ? `No ${type} yet` : `Choose a ${type}`}
        options={fitting.map((ref) => ({ value: ref.name, label: ref.name }))}
        disabled={locked}
        onChange={(path) => {
          if (path !== '') onFile(path);
        }}
      />
      {type === 'file' ? (
        <>
          <FileDrop
            label="Or upload one"
            files={[]}
            disabled={locked}
            onChange={(chosen) => {
              const [file] = chosen;
              // A file of the same name is replaced only in its own drawer, or in Files.
              const same = files.some((ref) => ref.name === file?.name);
              setTaken(same && file !== undefined ? file.name : null);
              if (same) return;
              void upload(chosen, (each) => each.name).then((sent) => {
                const [path] = sent ?? [];
                if (path !== undefined) latest.current?.(path);
              });
            }}
          />
          {taken !== null && (
            <p className={classes.problemText} role="alert">
              The workflow already has a file {taken}. Choose it above, or replace it in
              Files.
            </p>
          )}
          <UploadProgress state={state} error={error} />
        </>
      ) : (
        <BodyText size="sm" tone="secondary">
          Upload a folder in Files, then choose it here.
        </BodyText>
      )}
    </div>
  );
}

/**
 * The drawer of a file of the workflow a step reads: which file it is, which
 * steps read it, and a way to have the task give it instead, as an input.
 */
export function FilePanel({
  workflow,
  path,
  files,
  listed,
  staging,
  change,
  onMoved,
  onSupplied,
}: {
  workflow: Workflow;
  /** The file or folder of the box selected. */
  path: string;
  /** The workflow's files and folders, saved and staged. */
  files: Ref[];
  /** Whether the saved files are read yet, so `files` holds every one. */
  listed: boolean;
  staging: Staging;
  change: Change;
  /** The steps read the file at `path` now, which the drawer follows. */
  onMoved: (path: string) => void;
  /** The file is the input `id` now, which the drawer follows. */
  onSupplied: (id: string) => void;
}) {
  const type = fileType(path);
  const fitting = files.filter((ref) => fileType(ref.name) === type);
  const known = fitting.some((ref) => ref.name === path);
  const readers = workflow.steps.flatMap((step) =>
    Object.entries(step.with)
      .filter(([, value]) =>
        refsOf(value).some((ref) => ref.kind === 'workflow' && ref.name === path),
      )
      .map(([port]) => `${step.id}.${port}`),
  );
  return (
    <section className={classes.panel} aria-label="The workflow file">
      <BodyText size="sm" tone="secondary">
        A {type} of this workflow: saved with it and with every version it publishes,
        and the same on every run. The task does not give it.
      </BodyText>
      <Select
        label={`The ${type}`}
        value={path}
        options={[
          ...(known ? [] : [{ value: path, label: path }]),
          ...fitting.map((ref) => ({ value: ref.name, label: ref.name })),
        ]}
        onChange={(to) => {
          if (to === path) return;
          change((values) => moveFile(values, path, to));
          onMoved(to);
        }}
      />
      {listed && !known && (
        <p className={classes.problemText}>
          {path} is not among this workflow’s files yet. Upload it below, or choose
          another.
        </p>
      )}
      <Part>Read by</Part>
      <BodyText size="sm">
        {readers.length === 0 ? 'Nothing yet' : readers.join(', ')}
      </BodyText>
      <EditOnly>
        <BoxFiles key={path} path={path} staging={staging} />
        <div>
          <Button
            size="xs"
            variant="secondary"
            onClick={() => {
              const id = freeName(idOfPath(path), sharedNames(workflow), '_');
              change((values) => fileToInput(values, path, id, type));
              onSupplied(id);
            }}
          >
            Let the task supply it instead
          </Button>
        </div>
      </EditOnly>
    </section>
  );
}

export function InputsPanel({
  workflow,
  pinned,
  id,
  files,
  staging,
  change,
  onRenamed,
  onGiven,
}: {
  workflow: Workflow;
  pinned: Pinned;
  /** The input of the box selected. */
  id: string;
  /** The workflow's files and folders, saved and staged. */
  files: Ref[];
  staging: Staging;
  change: Change;
  /** The input was renamed `id`, which the drawer follows. */
  onRenamed: (id: string) => void;
  /** The input is the workflow's file at `path` now, which the drawer follows. */
  onGiven: (path: string) => void;
}) {
  const shown = workflow.inputs.filter((input) => input.id === id);
  return (
    <section className={classes.panel} aria-label="The inputs">
      <BodyText size="sm" tone="secondary">
        An input: what a task gives this workflow for each run, such as a time limit, or
        what each entrant gives, such as their program. The task’s form names it by its
        title.
      </BodyText>
      <ul className={classes.list}>
        {shown.map((input) => (
          <InputRow
            key={input.id}
            workflow={workflow}
            input={input}
            pinned={pinned}
            files={files}
            staging={staging}
            change={change}
            onRenamed={onRenamed}
            onGiven={onGiven}
          />
        ))}
      </ul>
    </section>
  );
}

function EntryRow({
  workflow,
  primitives,
  boxes,
  entry,
  pinned,
  change,
}: {
  workflow: Workflow;
  primitives: Map<string, PrimitiveInfo>;
  boxes: ReadonlyMap<string, BoxDecl>;
  entry: OutputEntry;
  pinned: Pinned;
  change: Change;
}) {
  const from = entry.from;
  const type = outputType(workflow, primitives, from, boxes);
  const isNumber = type === 'number';
  // What the file reads is still shown when it is not offered, so From says what it is.
  const sources = outputSources(workflow, primitives, boxes);
  const offered =
    from === null || from.kind !== 'steps' || sources.some((ref) => sameRef(ref, from))
      ? sources
      : [...sources, from];
  const write = (next: Partial<EntryFields>) => {
    const reads = next.from ?? from;
    if (reads === null) return;
    change((values) =>
      setEntry(
        values,
        entry.name,
        entryFields(entry, outputType(workflow, primitives, reads, boxes), {
          ...next,
          from: reads,
        }),
      ),
    );
  };
  return (
    <li className={classes.declaration} aria-label={`The output ${entry.name}`}>
      <CommitField
        label="Key"
        value={entry.name}
        apply={(name) => {
          if (name !== entry.name && sharedNames(workflow).includes(name)) return TAKEN;
          change((values) => renameEntry(values, entry.name, name));
          return null;
        }}
      />
      <CommitField
        label="Display name (optional)"
        value={entry.title ?? ''}
        placeholder={entry.name}
        apply={(written) => {
          write({ title: formText(written) });
          return null;
        }}
      />
      <Select
        label="From"
        value={from !== null ? refLabel(from) : ''}
        placeholder="Nothing yet"
        options={offered.map((ref) => ({ value: refLabel(ref), label: refWords(ref) }))}
        onChange={(chosen) => {
          const ref = offered.find((found) => refLabel(found) === chosen);
          if (ref !== undefined) write({ from: ref });
        }}
      />
      {(isNumber || entry.unit !== null) && (
        // Only a number takes one; text shows one only to clear it.
        <CommitField
          label="Unit"
          value={entry.unit ?? ''}
          placeholder="ms"
          description={
            type === null || isNumber
              ? undefined
              : 'Only a number takes a unit, so clear this one.'
          }
          apply={(written) => {
            write({ unit: formText(written) });
            return null;
          }}
        />
      )}
      {(pinned.entries.get(entry.name) ?? []).map((problem) => (
        <p key={problem.message} className={classes.problemText}>
          {problem.message}
        </p>
      ))}
      <EditOnly>
        <div>
          <Button
            size="xs"
            variant="danger"
            onClick={() => change((values) => removeEntry(values, entry.name))}
          >
            Remove {entry.name} from the outputs
          </Button>
        </div>
      </EditOnly>
    </li>
  );
}

export function OutputsPanel({
  workflow,
  primitives,
  boxes,
  pinned,
  change,
}: {
  workflow: Workflow;
  primitives: Map<string, PrimitiveInfo>;
  boxes: ReadonlyMap<string, BoxDecl>;
  pinned: Pinned;
  change: Change;
}) {
  const sources = outputSources(workflow, primitives, boxes);
  const [chosen, setChosen] = useState('');
  return (
    <section className={classes.panel} aria-label="Outputs">
      <BodyText size="sm" tone="secondary">
        What each run gives, such as the time a program took. A task reads each as a
        column of its runs, and a workflow that uses this one as a box wires them on.
      </BodyText>
      <ul className={classes.list}>
        {workflow.outputs.map((entry) => (
          <EntryRow
            key={entry.name}
            workflow={workflow}
            primitives={primitives}
            boxes={boxes}
            entry={entry}
            pinned={pinned}
            change={change}
          />
        ))}
      </ul>
      {sources.length > 0 && (
        <EditOnly>
          <div className={classes.add}>
            <Select
              label="A step’s output to add"
              value={chosen}
              placeholder="Choose an output"
              options={sources.map((ref) => ({
                value: refLabel(ref),
                label: refWords(ref),
              }))}
              onChange={setChosen}
            />
            <div>
              <Button
                size="xs"
                disabled={chosen === ''}
                onClick={() => {
                  const ref = sources.find((found) => refLabel(found) === chosen);
                  if (ref === undefined) return;
                  const name = freeName(ref.output, sharedNames(workflow), '_');
                  change((values) => setEntry(values, name, { from: ref }));
                  setChosen('');
                }}
              >
                Add an output
              </Button>
            </div>
          </div>
        </EditOnly>
      )}
    </section>
  );
}
