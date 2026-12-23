import {
  GEOMETRY,
  WORKFLOW_PALETTE,
  boxHeight,
  layoutGraph,
  type GraphBox,
  type GraphWire,
  type Point,
  type Shape,
} from '../../flow/graph';
import { BOX } from '../../flow/box';
import { refsOf, type Ref, type Workflow } from '../model';
import { stepInputs, stepOutputs, type Catalogue } from '../catalogue';
import { declared, isReserved } from '../primitives';
import { refWords } from '../words';

/**
 * A workflow's graph as boxes and wires, worked out from its request alone,
 * so one request always draws one picture. `flow/graph.ts` places them.
 * Box keys, which the page and its tests find boxes by: `step:<index>`,
 * `input:<name>`, `file:<path>`, `outputs`.
 */

/** Space around the graph inside its frame, room for the handles. */
export const PAD = 32;

const SHAPE: Shape = { width: BOX.closed, gap: BOX.gap };

type BoxKind = 'step' | 'input' | 'file' | 'outputs';

export type Box = {
  key: string;
  kind: BoxKind;
  column: number;
  x: number;
  y: number;
  width: number;
  height: number;
  step: number | null;
  readers: string[];
  /** Ports down the left: a step's inputs, the outputs' entries. */
  left: string[];
  /** Ports down the right: a step's outputs, an input or a file itself. */
  right: string[];
  colour: string;
  open: boolean;
  /** A run workflow's step, drawn as a stack with a foot that opens it. */
  stacked: boolean;
  /** With a line under its head saying what is wrong, or that a newer version is out. */
  warned: boolean;
  /** With a line saying what it needs and gives, while it is closed. */
  needs: boolean;
};

type Slot = {
  key: string;
  column: number;
  x: number;
  y: number;
  width: number;
  height: number;
  source: string;
  /** The source's name, on the slot a wire enters first. */
  label: string | null;
  colour: string;
};

type Wire = {
  key: string;
  /** `inputs:<id>`, `workflow:<path>` or `steps:<index>.<output>`. */
  source: string;
  /** `port:<index>.<port>` or `outputs:<name>`. */
  target: string;
  from: { box: string; port: string };
  to: { box: string; port: string };
  points: Point[];
  colour: string;
};

/**
 * A link between two steps' boxes, from the higher to the lower: `down` and
 * `up` say which ends it runs to.
 */
type LinkLine = {
  /** `link:<index>`. */
  key: string;
  from: string;
  to: string;
  down: boolean;
  up: boolean;
  label: string;
};

export type Layout = {
  columns: number;
  boxes: Box[];
  /** Placed after the boxes, so a link moves none of them. */
  links: LinkLine[];
  /**
   * The inputs and files the steps read while they are hidden: each closed
   * and placed nowhere, for a step's tab to pop out.
   */
  hidden: Box[];
  slots: Slot[];
  wires: Wire[];
  width: number;
  height: number;
  crossings: number;
};

/**
 * The row a port stands on in its box: a port down the left on its own
 * row, from the first; one down the right on the rows under every port on
 * the left.
 */
export function rowOf(
  box: Pick<Box, 'left' | 'right'>,
  side: 'left' | 'right',
  port: string,
): number {
  return side === 'left'
    ? Math.max(box.left.indexOf(port), 0)
    : box.left.length + Math.max(box.right.indexOf(port), 0);
}

export const OUTPUTS_BOX = 'outputs';

export function stepBox(index: number): string {
  return `step:${String(index)}`;
}

/** The key of the box a wire from `ref` leaves. */
export function boxOf(ref: Ref, workflow: Workflow): string {
  if (ref.kind === 'inputs') return `input:${ref.name}`;
  if (ref.kind === 'workflow') return `file:${ref.name}`;
  return stepBox(workflow.steps.findIndex((step) => step.id === ref.name));
}

/** The first step of an id wins. */
function stepIndexes(workflow: Workflow): Map<string, number> {
  const found = new Map<string, number>();
  workflow.steps.forEach((step, index) => {
    if (!found.has(step.id)) found.set(step.id, index);
  });
  return found;
}

/** An input no step reads is drawn either way, so it can be found. */
export type Drawn = {
  open: ReadonlySet<string> | 'all';
  /** The boxes with a line under their head. */
  warned?: Pick<ReadonlySet<string>, 'has'>;
  inputs?: 'shown' | 'hidden';
};

/**
 * An optional port is drawn only once it is given. The step's panel lists
 * them all.
 */
function stepPorts(workflow: Workflow, catalogue: Catalogue) {
  const indexes = stepIndexes(workflow);
  const left = workflow.steps.map((step) => {
    const declaredPorts = stepInputs(catalogue, step) ?? [];
    const given = Object.keys(step.with);
    return [
      ...declaredPorts
        .filter((port) => !port.optional || given.includes(port.name))
        .map((port) => port.name),
      ...given.filter((port) => !declaredPorts.some((found) => found.name === port)),
    ];
  });
  const right = workflow.steps.map((step) =>
    stepOutputs(catalogue, step).map((output) => output.name),
  );
  const reads = (ref: Ref, before: number) => {
    if (ref.kind !== 'steps') return;
    const index = indexes.get(ref.name);
    if (index === undefined || index >= before) return;
    const outputs = right[index];
    if (
      outputs !== undefined &&
      !outputs.includes(ref.output) &&
      !isReserved(catalogue.primitives, workflow.steps[index], ref.output)
    )
      outputs.push(ref.output);
  };
  workflow.steps.forEach((step, index) => {
    for (const value of Object.values(step.with))
      for (const ref of refsOf(value)) reads(ref, index);
  });
  for (const entry of workflow.outputs)
    if (entry.from !== null) reads(entry.from, Infinity);
  return { left, right };
}

type Draft = Omit<Box, 'x' | 'y' | 'height' | 'width' | 'colour' | 'column'> & {
  order: number[];
};

type Ports = ReturnType<typeof stepPorts>;

/** The steps that read an input or a file, and the first of their ports that does. */
type Use = { readers: number[]; port: number };

/** By `inputs:<id>` and `workflow:<path>`. */
function usesOf(workflow: Workflow, ports: Ports): Map<string, Use> {
  const inputs = new Set(workflow.inputs.map((input) => input.id));
  const uses = new Map<string, Use>();
  workflow.steps.forEach((step, index) => {
    for (const [port, value] of Object.entries(step.with))
      for (const ref of refsOf(value)) {
        if (ref.kind === 'steps' || (ref.kind === 'inputs' && !inputs.has(ref.name)))
          continue;
        const key = `${ref.kind}:${ref.name}`;
        const use = uses.get(key) ?? { readers: [], port: Infinity };
        uses.set(key, use);
        if (use.readers.at(-1) !== index) use.readers.push(index);
        if (use.readers[0] === index)
          use.port = Math.min(use.port, ports.left[index]?.indexOf(port) ?? 0);
      }
  });
  return uses;
}

/** Each step's column among the steps alone, from 1, so the files never move it. */
function stepColumns(workflow: Workflow, indexes: Map<string, number>): number[] {
  const columns: number[] = [];
  workflow.steps.forEach((step, index) => {
    const before = Object.values(step.with)
      .flatMap(refsOf)
      .map((ref) => (ref.kind === 'steps' ? indexes.get(ref.name) : undefined))
      .map((read) => (read === undefined ? 0 : (columns[read] ?? 0)));
    columns[index] = Math.max(0, ...before) + 1;
  });
  return columns;
}

function draftsOf(
  workflow: Workflow,
  catalogue: Catalogue,
  ports: Ports,
  uses: Map<string, Use>,
  { open, warned }: Pick<Drawn, 'open' | 'warned'>,
): Draft[] {
  const draft = (
    kind: BoxKind,
    key: string,
    order: number[],
    rest: Partial<Draft>,
  ): Draft => ({
    kind,
    key,
    order,
    step: null,
    readers: [],
    left: [],
    right: [],
    open: open === 'all' || open.has(key),
    stacked: false,
    warned: warned?.has(key) ?? false,
    needs: false,
    ...rest,
  });
  const readers = (use: Use | undefined) =>
    (use?.readers ?? []).map((index) => workflow.steps[index]?.id ?? '');
  const files = [...uses].filter(([key]) => key.startsWith('workflow:'));
  return [
    ...workflow.steps.map((step, index) => {
      const left = ports.left[index] ?? [];
      const right = ports.right[index] ?? [];
      return draft('step', stepBox(index), [index, 1], {
        step: index,
        left,
        right,
        stacked:
          declared(catalogue.primitives, step) === null &&
          catalogue.boxes.has(step.use),
        needs: left.length + right.length > 0,
      });
    }),
    ...workflow.inputs.map(({ id }, place) => {
      const use = uses.get(`inputs:${id}`);
      const order = [use?.readers[0] ?? Infinity, 0, 0, use?.port ?? 0, place];
      return draft('input', `input:${id}`, order, {
        readers: readers(use),
        right: [id],
      });
    }),
    ...files.map(([key, use], place) => {
      const path = key.slice('workflow:'.length);
      const order = [use.readers[0] ?? Infinity, 0, 1, use.port, place];
      return draft('file', `file:${path}`, order, {
        readers: readers(use),
        right: [path],
      });
    }),
    draft('outputs', OUTPUTS_BOX, [Infinity, 2], {
      left: workflow.outputs.map((entry) => entry.name),
      open: true,
    }),
  ];
}

type SourcedWire = GraphWire & { source: string; target: string };

function wiresOf(
  workflow: Workflow,
  catalogue: Catalogue,
  indexes: Map<string, number>,
  drawn: ReadonlySet<string>,
): SourcedWire[] {
  const wires: SourcedWire[] = [];
  const connect = (
    ref: Ref,
    before: number,
    to: Pick<SourcedWire, 'to' | 'toPort' | 'target'>,
  ) => {
    if (ref.kind !== 'steps') {
      const from = boxOf(ref, workflow);
      if (drawn.has(from))
        wires.push({
          ...to,
          source: `${ref.kind}:${ref.name}`,
          from,
          fromPort: ref.name,
        });
      return;
    }
    const index = indexes.get(ref.name);
    if (
      index === undefined ||
      index >= before ||
      isReserved(catalogue.primitives, workflow.steps[index], ref.output)
    )
      return;
    wires.push({
      ...to,
      source: `steps:${String(index)}.${ref.output}`,
      from: stepBox(index),
      fromPort: ref.output,
      label: refWords(ref),
    });
  };
  workflow.steps.forEach((step, index) => {
    for (const [port, value] of Object.entries(step.with))
      for (const ref of refsOf(value))
        connect(ref, index, {
          to: stepBox(index),
          toPort: port,
          target: `port:${String(index)}.${port}`,
        });
  });
  for (const { name, from } of workflow.outputs)
    if (from !== null)
      connect(from, Infinity, {
        to: OUTPUTS_BOX,
        toPort: name,
        target: `outputs:${name}`,
      });
  return wires;
}

function linksOf(
  workflow: Workflow,
  indexes: Map<string, number>,
  boxes: Box[],
): LinkLine[] {
  const boxAt = (id: string) => boxes.find((box) => box.step === indexes.get(id));
  return workflow.links.flatMap((link, index) => {
    const a = link === null ? undefined : boxAt(link.from);
    const b = link === null ? undefined : boxAt(link.to);
    if (link === null || a === undefined || b === undefined || a === b) return [];
    const down = a.y < b.y || (a.y === b.y && a.x <= b.x);
    const [upper, lower] = down ? [a, b] : [b, a];
    return [
      {
        key: `link:${String(index)}`,
        from: upper.key,
        to: lower.key,
        down: link.both || down,
        up: link.both || !down,
        label: `Link ${link.from} ${link.both ? 'and' : 'to'} ${link.to}`,
      },
    ];
  });
}

const ROLES = {
  step: undefined,
  input: 'input',
  file: 'file',
  outputs: 'output',
} as const satisfies Record<BoxKind, GraphBox['role']>;

function graphBox(draft: Draft, stepColumn: number[]): GraphBox {
  return {
    id: draft.key,
    role: ROLES[draft.kind],
    ports: [
      ...draft.left.map((name) => ({ name, side: 'in' as const })),
      ...draft.right.map((name) => ({ name, side: 'out' as const })),
    ],
    open: draft.open,
    // After the inputs' column and the files'.
    least: draft.step === null ? undefined : (stepColumn[draft.step] ?? 1) + 1,
    order: draft.order,
    wide: BOX.open,
    warned: draft.warned,
    below:
      (draft.kind === 'outputs' ? GEOMETRY.row : 0) +
      (!draft.open && draft.needs ? BOX.line : 0) +
      (draft.stacked ? BOX.foot : 0),
  };
}

type Place = Pick<Box, 'column' | 'x' | 'y' | 'width' | 'height' | 'colour'>;

function boxAt({ order, ...draft }: Draft, place: Place): Box {
  void order;
  return { ...draft, ...place };
}

function hiddenBox(draft: Draft): Box {
  const file = draft.kind === 'file';
  return boxAt(
    { ...draft, open: false },
    {
      column: file ? 1 : 0,
      x: 0,
      y: 0,
      width: BOX.closed,
      height: boxHeight({ id: draft.key, ports: [], warned: draft.warned }, SHAPE),
      colour: file ? WORKFLOW_PALETTE.file : WORKFLOW_PALETTE.input,
    },
  );
}

export function layoutWorkflow(
  workflow: Workflow,
  catalogue: Catalogue,
  { open, warned, inputs = 'shown' }: Drawn,
): Layout {
  const indexes = stepIndexes(workflow);
  const ports = stepPorts(workflow, catalogue);
  const uses = usesOf(workflow, ports);
  const columns = stepColumns(workflow, indexes);
  const drafts = draftsOf(workflow, catalogue, ports, uses, { open, warned });

  // Only an input and a file have readers.
  const hides = ({ readers }: Draft) => inputs === 'hidden' && readers.length > 0;
  const drawn = new Map(
    drafts.filter((draft) => !hides(draft)).map((draft) => [draft.key, draft]),
  );
  const wires = wiresOf(workflow, catalogue, indexes, new Set(drawn.keys()));
  // With nothing drawn before them, the first steps leave room for their tabs.
  const tabbed =
    inputs === 'hidden' &&
    ![...drawn.values()].some(({ kind }) => kind === 'input' || kind === 'file') &&
    [...uses.values()].some((use) => use.readers.some((index) => columns[index] === 1));
  const laid = layoutGraph(
    [...drawn.values()].map((draft) => graphBox(draft, columns)),
    wires,
    { shape: SHAPE, palette: WORKFLOW_PALETTE, left: tabbed ? BOX.tab : 0 },
  );

  const boxes = laid.boxes.map(({ box, column, x, y, width, height, colour }) => {
    const draft = drawn.get(box.id);
    if (draft === undefined) throw new Error(`${box.id} has no draft`);
    return boxAt(draft, { column, x, y, width, height, colour });
  });
  return {
    columns: laid.columns,
    boxes,
    links: linksOf(workflow, indexes, boxes),
    hidden: drafts.filter(hides).map(hiddenBox),
    slots: laid.slots.map(({ from, fromPort, ...slot }) => {
      // Every slot is a wire's, and the wires from one port share a source.
      const source =
        wires.find((wire) => wire.from === from && wire.fromPort === fromPort)
          ?.source ?? '';
      return { ...slot, source, key: `slot:${source}:${String(slot.column)}` };
    }),
    wires: laid.wires.map(({ wire, points, colour }) => ({
      key: `${wire.source}>${wire.target}`,
      source: wire.source,
      target: wire.target,
      from: { box: wire.from, port: wire.fromPort },
      to: { box: wire.to, port: wire.toPort },
      points,
      colour,
    })),
    width: laid.width,
    height: laid.height,
    crossings: laid.crossings,
  };
}
