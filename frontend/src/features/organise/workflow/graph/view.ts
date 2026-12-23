import type { DefinitionProblem } from '@/api/schema';
import { GEOMETRY, rowsTop } from '../../flow/graph';
import { outputType, stepInputs, stepOutputs, type StepInput } from '../catalogue';
import type { Warning } from '../draft/pins';
import type { Target } from '../draft/wiring';
import { refsOf, type Ref, type Workflow } from '../model';
import { declared } from '../primitives';
import {
  boxName,
  entryMarks,
  fileType,
  needsWords,
  portMarks,
  primitiveTitle,
  readersWords,
  refWords,
  typeWords,
} from '../words';
import type { Drawing } from './drawing';
import { NEW_OUTPUT, targetAt, targetOf } from './ends';
import { boxOf, rowOf, type Box } from './layout';
import type { Notice } from './notice';

/**
 * What each box and port shows, as plain data. A box or port is drawn again
 * only when what it shows changes: drawing every box on each change made the
 * editor slow.
 */

export type Side = 'left' | 'right';

export type RowView = {
  port: string;
  /** What the row reads as: an output by its title, its key only where it has none. */
  name: string;
  side: Side;
  top: number;
  /** A step's output, and the first of them. */
  output: boolean;
  firstOutput: boolean;
  /** While a wire is dragged: this port would take it, or why it would not. */
  offered: boolean;
  refused: string | null;
  title: string | undefined;
  /** The outputs' row for one not made yet, which a wire is dropped on. */
  isNew: boolean;
  /** What its menu is called; null where it has none. */
  label: string | null;
  optional: boolean;
  problems: DefinitionProblem[];
  /** Its type, its marks and its value, in words. */
  said: string;
  /** Whether the wire last dropped here was refused, while its box says why. */
  noticed: boolean;
};

export type HeadView = {
  title: string;
  /** The kind of box, in the pill beside its name. */
  pill: string | null;
  what: string | null;
  ref: string | null;
  description: string | null;
};

/**
 * An input or a file of the workflow a box reads that is not drawn, as its
 * box would show it, and the ports it feeds.
 */
export type Fed = {
  key: string;
  kind: Box['kind'];
  name: string;
  colour: string;
  height: number;
  head: HeadView;
  ports: string[];
};

export type BoxData = {
  key: string;
  kind: Box['kind'];
  /** A step's place in `steps:`, so a workflow box's Open can name it. */
  step: number | null;
  name: string;
  colour: string;
  selected: boolean;
  /** Drawn with its ports' rows; closed, it is its head and a line or two. */
  open: boolean;
  stacked: boolean;
  head: HeadView;
  warning: Warning | null;
  needs: string | null;
  /** Whether a closed box has a pin on each side, and gives one output, which its pin drags. */
  pins: { left: boolean; right: boolean; single: boolean };
  /** While a wire is dragged, whether this closed box would take it, or why not. */
  drop: { refused: string | null } | null;
  rows: RowView[];
  /** The inputs and files it reads that are not drawn, which a tab on its left pops out. */
  fed: Fed[];
  /** Why the wire last dropped on one of its ports was refused, while that shows. */
  notice: { reason: string; count: number } | null;
};

/** What the graph shows now of its drawing. */
export type Seen = {
  drawing: Drawing;
  selected: string | null;
  dragging: Ref | null;
  refusal: (source: Ref, target: Target) => string | null;
  notice: Notice | null;
  label: (box: Box, port: string, side: Side) => string | null;
};

type Step = Workflow['steps'][number];

/** What a row says of its port, whichever box the port is on. */
type Port = {
  name?: string;
  type: string | null;
  optional?: boolean;
  marks?: string[];
  given?: string | null;
  problems?: DefinitionProblem[];
};

/** The box of an input or a file that is not drawn, which a tab pops out. */
function unboxed({ layout, workflow }: Drawing, ref: Ref): Box | null {
  const key = boxOf(ref, workflow);
  return layout.hidden.find((box) => box.key === key) ?? null;
}

/**
 * What a step's port is given, in words: a value, or where its wire comes
 * from. A wire the layout cannot draw, such as one from a step written after
 * this one, is in the file all the same. An input or a file not drawn is
 * listed by the box's tab, and several values by their wires, so neither is
 * said here.
 */
function givenWords(drawing: Drawing, step: Step, at: number, port: string) {
  const value = step.with[port];
  if (value === undefined) return 'nothing yet';
  if (value.kind === 'mapping' || value.kind === 'list') return null;
  if (value.kind === 'literal') return `= ${JSON.stringify(value.value)}`;
  if (value.kind === 'invalid') return 'a value no port takes';
  if (unboxed(drawing, value.ref) !== null) return null;
  const words = refWords(value.ref);
  const target = `port:${String(at)}.${port}`;
  return drawing.layout.wires.some((wire) => wire.target === target)
    ? words
    : `${words}, not drawn`;
}

/** A folder port the server says takes a file too. */
function takesWords(input: StepInput | undefined): string | null {
  return input?.type === 'folder' && input.accepts.includes('file')
    ? 'file or folder'
    : (input?.type ?? null);
}

/** Reads each port of `box`, its declarations found once for all of them. */
function portsOf(drawing: Drawing, box: Box): (port: string, side: Side) => Port {
  const { workflow, catalogue, pins } = drawing;
  if (box.kind === 'file') return (port) => ({ type: fileType(port) });
  if (box.kind === 'input')
    return (port) => {
      const input = workflow.inputs.find((found) => found.id === port);
      return {
        type: input?.type ?? null,
        optional: input?.optional,
        problems: pins.inputs.get(port),
      };
    };
  if (box.kind === 'outputs')
    return (port) => {
      const entry = workflow.outputs.find((found) => found.name === port);
      const from = entry?.from ?? null;
      return {
        name: entry?.title ?? port,
        type: outputType(workflow, catalogue, from),
        marks: entry && entryMarks(entry),
        given: from === null ? 'nothing yet' : refWords(from),
        problems: pins.entries.get(port),
      };
    };
  const at = box.step ?? -1;
  const step = workflow.steps[at];
  if (step === undefined) return () => ({ type: null });
  const primitive = declared(catalogue.primitives, step);
  const inputs = stepInputs(catalogue, step);
  const outputs = stepOutputs(catalogue, step);
  return (port, side) => {
    if (side === 'right')
      return { type: outputs.find((output) => output.name === port)?.type ?? null };
    const input = inputs?.find((found) => found.name === port);
    return {
      type: takesWords(input),
      optional: input?.optional,
      marks: primitive === null ? [] : portMarks(primitive, port),
      given: givenWords(drawing, step, at, port),
      problems: pins.ports.get(`${String(at)}.${port}`),
    };
  };
}

/** While a wire is dragged, whether `target` would take it, or why not. */
function offerOf({ dragging, refusal }: Seen, target: Target | null) {
  if (dragging === null || target === null) return { offered: false, refused: null };
  const refused = refusal(dragging, target);
  return { offered: refused === null, refused };
}

function rowsOf(seen: Seen, box: Box): RowView[] {
  const noticed = seen.notice?.box === box.key ? seen.notice.port : null;
  const portAt = portsOf(seen.drawing, box);
  const view = (port: string, side: Side, row: number): RowView => {
    const {
      name = port,
      type,
      optional = false,
      marks = [],
      given = null,
      problems = [],
    } = portAt(port, side);
    const isNew = port === NEW_OUTPUT;
    const { offered, refused } = offerOf(
      seen,
      side === 'left' ? targetAt(box, port) : null,
    );
    const said = [type, ...marks, given].filter((part) => part !== null).join(' · ');
    const output = box.kind === 'step' && side === 'right';
    return {
      port,
      name,
      side,
      top: rowsTop(box) + row * GEOMETRY.row,
      output,
      firstOutput: output && box.right[0] === port,
      offered,
      refused,
      title:
        refused ?? problems[0]?.message ?? (isNew ? undefined : `${port} · ${said}`),
      isNew,
      label: isNew ? null : seen.label(box, port, side),
      optional,
      problems,
      said,
      noticed: noticed === port,
    };
  };
  const left = box.kind === 'outputs' ? [...box.left, NEW_OUTPUT] : box.left;
  return [
    ...left.map((port, row) => view(port, 'left', row)),
    ...box.right.map((port) => view(port, 'right', rowOf(box, 'right', port))),
  ];
}

function stepHead({ workflow, catalogue }: Drawing, box: Box): HeadView {
  const step = workflow.steps[box.step ?? -1];
  const primitive = step === undefined ? null : declared(catalogue.primitives, step);
  const use = step?.use ?? null;
  return {
    title: step?.id || '(no name)',
    pill: box.stacked ? 'workflow' : primitive !== null ? 'primitive' : null,
    what: primitive && primitiveTitle(primitive),
    ref: use,
    description:
      primitive !== null
        ? primitive.description
        : (catalogue.boxes.get(use ?? '')?.description ?? null),
  };
}

function headOf(drawing: Drawing, box: Box): HeadView {
  const { inputs, outputs } = drawing.workflow;
  const [name = ''] = box.right;
  switch (box.kind) {
    case 'step':
      return stepHead(drawing, box);
    case 'input': {
      const input = inputs.find((found) => found.id === name);
      const what = input && [typeWords(input.type), input.title];
      return {
        title: name,
        pill: 'input',
        what: what?.filter((part) => part !== null).join(' · ') ?? null,
        ref: null,
        description: input?.help ?? readersWords(box.readers),
      };
    }
    case 'file':
      return {
        title: name,
        pill: 'workflow file',
        what: `${typeWords(fileType(name))} · the same on every run`,
        ref: null,
        description: readersWords(box.readers),
      };
    case 'outputs':
      return {
        title: 'Outputs',
        pill: String(outputs.length),
        what: 'What each run gives',
        ref: null,
        // Each is written out on its row.
        description: outputs.length === 0 ? 'None yet.' : null,
      };
  }
}

/**
 * The inputs and files a box reads that are not drawn: a step's, with the
 * ports each feeds, and the inputs an output gives back.
 */
function fedOf(drawing: Drawing, box: Box): Fed[] {
  const { workflow } = drawing;
  const step = box.step === null ? undefined : workflow.steps[box.step];
  const read: [port: string, ref: Ref][] =
    box.kind === 'outputs'
      ? workflow.outputs.flatMap(({ name, from }) =>
          from?.kind === 'inputs' ? [[name, from]] : [],
        )
      : Object.entries(step?.with ?? {}).flatMap(([port, value]) =>
          refsOf(value).map((ref): [string, Ref] => [port, ref]),
        );
  const found = new Map<string, Fed>();
  for (const [port, ref] of read) {
    const hidden = unboxed(drawing, ref);
    if (hidden === null) continue;
    const fed = found.get(hidden.key) ?? {
      key: hidden.key,
      kind: hidden.kind,
      name: boxName(hidden, workflow),
      colour: hidden.colour,
      height: hidden.height,
      head: headOf(drawing, hidden),
      ports: [],
    };
    if (!fed.ports.includes(port)) fed.ports.push(port);
    found.set(hidden.key, fed);
  }
  return [...found.values()];
}

/** Whether a closed box would take the wire being dragged; the box it comes from takes nothing of it. */
function dropOn({ drawing, dragging, refusal }: Seen, box: Box): BoxData['drop'] {
  if (dragging === null || box.open) return null;
  const step = box.step === null ? undefined : drawing.workflow.steps[box.step];
  if (dragging.kind === 'steps' && step?.id === dragging.name) return null;
  const whole = targetOf(box);
  return whole && { refused: refusal(dragging, whole) };
}

export function boxData(seen: Seen, box: Box): BoxData {
  const { drawing, notice } = seen;
  return {
    key: box.key,
    kind: box.kind,
    step: box.step,
    name: boxName(box, drawing.workflow),
    colour: box.colour,
    selected: seen.selected === box.key,
    open: box.open,
    stacked: box.stacked,
    head: headOf(drawing, box),
    warning: drawing.warned.get(box.key) ?? null,
    needs: !box.open && box.needs ? needsWords(box.left, box.right) : null,
    pins: {
      left: box.kind === 'outputs' || box.left.length > 0,
      right: box.right.length > 0,
      single: box.right.length === 1,
    },
    drop: dropOn(seen, box),
    rows: box.open ? rowsOf(seen, box) : [],
    fed: fedOf(drawing, box),
    notice:
      notice?.box === box.key ? { reason: notice.reason, count: notice.count } : null,
  };
}
