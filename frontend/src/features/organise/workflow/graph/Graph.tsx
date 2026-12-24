import { memo, useLayoutEffect, useMemo, useRef } from 'react';
import {
  BaseEdge,
  MarkerType,
  getStraightPath,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import { useKept } from '@/lib/use-kept';
import type { MenuEntry } from '@/ui/ActionMenu';
import { Canvas, WireView, type WireEdge } from '../../flow/Canvas';
import { marking } from '../../flow/graph';
import type { Target } from '../draft/wiring';
import type { Ref } from '../model';
import { ActionsContext, type Actions } from './actions';
import { BoxView, type BoxNode } from './BoxView';
import type { Drawing } from './drawing';
import { LINK_IN, LINK_OUT } from './ends';
import classes from './graph.module.css';
import { PAD, type Box } from './layout';
import type { Notice } from './notice';
import { useMoreSideways } from './use-more-sideways';
import { useReveal } from './use-reveal';
import { useWireDrags, type Drags } from './use-wire-drags';
import { boxData, type Side } from './view';

type SlotNode = Node<{ label: string | null; colour: string }, 'slot'>;
type LinkEdge = Edge<{ marked: boolean }, 'link'>;

/**
 * What makes the graph one to edit: wires and links are dragged, and each
 * port is also a button whose menu does what a drag does, for the keyboard.
 */
export type Wiring = Drags & {
  dragging: Ref | null;
  /** Why the last wire was refused, while that shows. */
  notice: Notice | null;
  /** Why a wire from `source` can't be dropped on `target`. */
  refusal: (source: Ref, target: Target) => string | null;
  /** What a port's menu is called. */
  label: (box: Box, port: string, side: Side) => string | null;
  /** What it offers, built only when it opens. */
  entries: (box: Box, port: string, side: Side) => MenuEntry[];
};

const READ_ONLY: Wiring = {
  dragging: null,
  notice: null,
  refusal: () => null,
  label: () => null,
  entries: () => [],
  onDrag: () => undefined,
  onConnect: () => undefined,
  onLift: () => undefined,
  onLink: () => undefined,
};

/** Where a wire that crosses a column passes, named by where it comes from. */
const SlotView = memo(function SlotView({ data }: NodeProps<SlotNode>) {
  return (
    <div className={classes.slot} style={{ color: data.colour }}>
      {data.label !== null && <span className={classes.slotLabel}>{data.label}</span>}
    </div>
  );
});

const LinkView = memo(function LinkView({
  sourceX,
  sourceY,
  targetX,
  targetY,
  markerStart,
  markerEnd,
  data,
}: EdgeProps<LinkEdge>) {
  const [path] = getStraightPath({ sourceX, sourceY, targetX, targetY });
  return (
    <BaseEdge
      path={path}
      markerStart={markerStart}
      markerEnd={markerEnd}
      interactionWidth={16}
      style={{
        stroke: 'var(--unicon-text-secondary)',
        strokeDasharray: '6 4',
        strokeWidth: data?.marked === true ? 3 : 2,
        cursor: 'pointer',
      }}
    />
  );
});

const NODE_TYPES = { box: BoxView, slot: SlotView };
const EDGE_TYPES = { wire: WireView, link: LinkView };
const ARROW = { type: MarkerType.ArrowClosed, color: 'var(--unicon-text-secondary)' };
const ANY_CONNECTION = () => true;
// React Flow draws a wire's lift handle only when given this; a lifted wire
// is moved when it is dropped, in `onReconnectEnd`, which hears of a drop on
// nothing too.
const NO_RECONNECT = () => undefined;

/**
 * A wire's end is lifted off an open step's port, where it is the port's
 * value or one of its list: lifting one of a mapping's values would take the
 * others with it, and a closed box's wires all end on its one pin.
 */
function canLift({ workflow }: Drawing, box: Box | undefined, port: string): boolean {
  if (box?.open !== true || box.step === null) return false;
  const kind = workflow.steps[box.step]?.with[port]?.kind;
  return kind === 'wire' || kind === 'list';
}

function linksOf({ layout }: Drawing, selected: string | null): LinkEdge[] {
  return layout.links.map((link) => ({
    id: link.key,
    type: 'link',
    source: link.from,
    sourceHandle: LINK_OUT,
    target: link.to,
    targetHandle: LINK_IN,
    selectable: false,
    reconnectable: false,
    ariaLabel: link.label,
    ...(link.down && { markerEnd: ARROW }),
    ...(link.up && { markerStart: ARROW }),
    data: { marked: selected === link.key },
  }));
}

function wiresOf(
  drawing: Drawing,
  selected: string | null,
  editable: boolean,
): WireEdge[] {
  const boxes = new Map(drawing.layout.boxes.map((box) => [box.key, box]));
  // An input picked from a step's tab is not drawn, so no wire is its own.
  const drawn = selected !== null && boxes.has(selected) ? selected : null;
  return drawing.layout.wires.map(({ key, from, to, points, colour }) => ({
    id: key,
    type: 'wire',
    source: from.box,
    sourceHandle: boxes.get(from.box)?.open ? `out:${from.port}` : 'out:*',
    target: to.box,
    targetHandle: boxes.get(to.box)?.open ? `in:${to.port}` : 'in:*',
    reconnectable:
      editable && canLift(drawing, boxes.get(to.box), to.port) ? 'target' : false,
    selectable: false,
    data: { points, colour, ...marking(drawn, from.box, to.box) },
  }));
}

/**
 * The workflow drawn as boxes and wires; without `wiring`, only to look at.
 * Each box and port reads its data from `view.ts`, and where everything
 * stands from `layout.ts`.
 */
export function Graph({
  drawing,
  wiring,
  selected,
  picks = 0,
  onSelect,
  onOpenBox,
  cover = 0,
}: {
  drawing: Drawing;
  wiring?: Wiring;
  selected: string | null;
  /** How many times a box was picked: one more brings the box into view again. */
  picks?: number;
  onSelect: (key: string | null) => void;
  /** Opens the inside of the step at `index`. */
  onOpenBox: (index: number) => void;
  /** How much of the page's right a drawer covers. */
  cover?: number;
}) {
  const editing = wiring ?? READ_ONLY;
  const readOnly = wiring === undefined;
  const { layout } = drawing;
  const frame = useRef<HTMLDivElement>(null);
  useReveal(frame, layout, selected, picks, cover);
  const more = useMoreSideways(frame);

  // Worked out on every draw, and kept where equal to the last, here or by the
  // canvas, so React Flow and the boxes see a change only in what it touches.
  const seen = { drawing, selected, ...editing };
  const nodes: (BoxNode | SlotNode)[] = [
    ...layout.boxes.map((box): BoxNode => ({
      id: box.key,
      type: 'box',
      position: { x: box.x, y: box.y },
      width: box.width,
      height: box.height,
      data: boxData(seen, box),
      draggable: false,
      className: `nopan ${classes.node}`,
      // Above its neighbours while it says why a wire was refused.
      ...(editing.notice?.box === box.key && { zIndex: 10 }),
    })),
    ...layout.slots.map((slot): SlotNode => ({
      id: slot.key,
      type: 'slot',
      position: { x: slot.x, y: slot.y },
      width: slot.width,
      height: slot.height,
      data: { label: slot.label, colour: slot.colour },
      draggable: false,
      selectable: false,
      connectable: false,
    })),
  ];
  const edges = useKept<WireEdge | LinkEdge>([
    ...linksOf(drawing, selected),
    ...wiresOf(drawing, selected, !readOnly),
  ]);

  // What the parts do reads the graph as it was last drawn, so the parts
  // need not be drawn again when only a handler changed.
  const latest = useRef({ ...seen, onSelect, onOpenBox });
  useLayoutEffect(() => {
    latest.current = { ...seen, onSelect, onOpenBox };
  });
  const drags = useWireDrags(latest);
  const actions = useMemo((): Actions => {
    const boxAt = (key: string) =>
      latest.current.drawing.layout.boxes.find((box) => box.key === key);
    return {
      readOnly,
      select: (key) =>
        latest.current.onSelect(key === latest.current.selected ? null : key),
      entries: (key, port, side) => {
        const box = boxAt(key);
        return box === undefined ? [] : latest.current.entries(box, port, side);
      },
      openBox: (index) => latest.current.onOpenBox(index),
    };
  }, [readOnly]);

  return (
    <ActionsContext value={actions}>
      <div
        className={classes.frameEdges}
        data-more-left={more.left ? '' : undefined}
        data-more-right={more.right ? '' : undefined}
      >
        <Canvas
          frame={frame}
          className={classes.canvas}
          width={layout.width + cover}
          height={layout.height}
          pad={PAD}
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          edgeTypes={EDGE_TYPES}
          nodesConnectable={!readOnly}
          isValidConnection={ANY_CONNECTION}
          onPaneClick={() => onSelect(null)}
          onNodeClick={(event, node) => {
            const button = (event.target as HTMLElement).closest(
              'button, [role="menu"]',
            );
            if (button === null && node.type === 'box') actions.select(node.id);
          }}
          onEdgeClick={(_, edge) => {
            if (edge.type === 'link') actions.select(edge.id);
            else onSelect(null);
          }}
          onReconnect={readOnly ? undefined : NO_RECONNECT}
          {...drags}
        />
      </div>
    </ActionsContext>
  );
}
