import {
  createContext,
  memo,
  useCallback,
  useContext,
  useLayoutEffect,
  useRef,
} from 'react';
import type { Node, NodeProps } from '@xyflow/react';
import { useKept } from '@/lib/use-kept';
import { Stack } from '@/ui/layout';
import { Canvas, Ears, Pin, WireView, type WireEdge } from './Canvas';
import flow from './box.module.css';
import {
  COMPACT,
  GEOMETRY,
  HEAD,
  PIN,
  layoutGraph,
  marking,
  type GraphBox,
  type GraphPort,
  type GraphWire,
  type Palette,
  type Shape,
} from './graph';
import classes from './card-graph.module.css';

type BoxData = {
  box: GraphBox;
  colour: string;
  compact: boolean;
  selected: boolean;
  clickable: boolean;
};
type BoxNode = Node<BoxData, 'box'>;
/** Chooses a box, or none; the same function on every draw, so no box draws again for it. */
const ChooseContext = createContext<(id: string | null) => void>(() => undefined);

/**
 * A card's boxes and wires, drawn by React Flow as the workflow editor's
 * graph is, but only to look at. Clicking a box chooses it; clicking
 * outside every box lets it go.
 */
export function CardGraph({
  boxes,
  wires,
  selected,
  onSelect,
  shape,
  palette,
}: {
  boxes: GraphBox[];
  wires: GraphWire[];
  selected: string | null;
  onSelect?: (id: string | null) => void;
  shape: Shape;
  palette: Palette;
}) {
  const latest = useRef(onSelect);
  useLayoutEffect(() => {
    latest.current = onSelect;
  });
  const choose = useCallback((id: string | null) => latest.current?.(id), []);
  const layout = layoutGraph(
    boxes.map((box) => ({ ...box, warned: box.warn !== undefined })),
    wires,
    { shape, palette },
  );
  const open = new Set(
    layout.boxes.filter(({ box }) => box.open === true).map(({ box }) => box.id),
  );
  // Kept where equal to the last draw, so React Flow measures again only what changed.
  const nodes = useKept(
    layout.boxes.map(({ box, x, y, width, height, colour }): BoxNode => ({
      id: box.id,
      type: 'box',
      position: { x, y },
      width,
      height,
      data: {
        box,
        colour,
        compact: shape.compact === true,
        selected: box.id === selected,
        clickable: onSelect !== undefined && !open.has(box.id),
      },
    })),
  );
  const edges = useKept(
    layout.wires.map(({ wire, points, colour }): WireEdge => ({
      id: JSON.stringify([wire.from, wire.fromPort, wire.to, wire.toPort]),
      type: 'wire',
      source: wire.from,
      sourceHandle: open.has(wire.from) ? `out:${wire.fromPort}` : 'out',
      target: wire.to,
      targetHandle: open.has(wire.to) ? `in:${wire.toPort}` : 'in',
      data: {
        points,
        colour,
        ...marking(selected, wire.from, wire.to),
        label: wire.label,
      },
    })),
  );
  return (
    <ChooseContext value={choose}>
      <Canvas
        width={layout.width}
        height={layout.height}
        pad={PAD}
        nodes={nodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        nodesConnectable={false}
        nodesFocusable={false}
        edgesFocusable={false}
        deleteKeyCode={null}
        selectionKeyCode={null}
        multiSelectionKeyCode={null}
        zoomActivationKeyCode={null}
        onNodeClick={(_, node) => {
          if (node.data.clickable) choose(node.id);
        }}
        onPaneClick={() => choose(null)}
      />
    </ChooseContext>
  );
}

function Head({ box, compact }: { box: GraphBox; compact: boolean }) {
  return (
    <div
      className={`${flow.header} ${classes.head}`}
      data-compact={compact || undefined}
      style={{ height: compact ? COMPACT : HEAD }}
    >
      <span className={flow.titleLine}>
        <span className={flow.title}>{box.title}</span>
        <span>{box.kind}</span>
      </span>
      {box.description !== undefined && (
        <p className={flow.description} title={box.description}>
          {box.description}
        </p>
      )}
    </div>
  );
}

/** A closed box's pin on each side it has ports. */
function Pins({ box, top, colour }: { box: GraphBox; top: number; colour: string }) {
  const has = (side: GraphPort['side']) => box.ports.some((port) => port.side === side);
  return (
    <>
      {has('in') && <Pin side="left" id="in" top={top} colour={colour} />}
      {has('out') && <Pin side="right" id="out" top={top} colour={colour} />}
    </>
  );
}

const BoxView = memo(function BoxView({ data }: NodeProps<BoxNode>) {
  const { box, colour, compact, selected, clickable } = data;
  const choose = useContext(ChooseContext);
  const open = box.open === true;
  return (
    <>
      {box.stacked && <Ears colour={colour} />}
      <div
        role={clickable ? 'button' : open ? 'group' : 'img'}
        aria-label={`${box.title ?? box.id} ${box.kind ?? ''}`}
        tabIndex={clickable ? 0 : undefined}
        className={`${flow.box} ${classes.face}`}
        data-selected={selected || undefined}
        data-clickable={clickable || undefined}
        style={{ borderColor: colour }}
        onKeyDown={(event) => {
          if (!clickable || (event.key !== 'Enter' && event.key !== ' ')) return;
          event.preventDefault();
          choose(box.id);
        }}
      >
        <Head box={box} compact={compact} />
        {box.warn !== undefined && (
          <p className={`${flow.line} ${flow.headProblem}`}>{box.warn}</p>
        )}
        {!open && <Pins box={box} top={compact ? COMPACT / 2 : PIN} colour={colour} />}
        {open && (
          <Stack gap={0} role="list" aria-label={box.title}>
            {box.ports.map((port) => (
              <Row
                key={`${port.side}:${port.name}`}
                port={port}
                height={box.rowHeight}
                colour={colour}
              />
            ))}
          </Stack>
        )}
      </div>
    </>
  );
});

/** An open box's port, as the scoring card's Result lists its parts. */
function Row({
  port,
  height = GEOMETRY.row,
  colour,
}: {
  port: GraphPort;
  height?: number;
  colour: string;
}) {
  const name = port.label ?? port.name;
  return (
    <div
      role="listitem"
      className={classes.resultRow}
      style={{ height: height * (port.rows ?? 1) }}
      data-heading={port.heading || undefined}
    >
      {port.pin !== false && !port.heading && (
        <Pin
          side={port.side === 'in' ? 'left' : 'right'}
          id={`${port.side}:${port.name}`}
          top={height / 2}
          colour={colour}
        />
      )}
      {name !== '' && (
        <div className={classes.resultMain}>
          <span className={classes.resultName}>{name}</span>
          <span className={classes.resultKind}>{port.kind}</span>
          <span className={classes.resultWhen} data-shown={port.shown}>
            {port.when}
          </span>
        </div>
      )}
      {port.parts !== undefined && (
        <div className={classes.resultParts} tabIndex={0}>
          {port.parts.map((part) => (
            <span key={part} className={classes.resultTag} title={part}>
              {part}
            </span>
          ))}
        </div>
      )}
      {port.detail !== undefined && (
        <div className={classes.resultDetail} tabIndex={0}>
          {port.detail}
        </div>
      )}
    </div>
  );
}

const NODE_TYPES = { box: BoxView };
const EDGE_TYPES = { wire: WireView };
/** Space around the graph inside its frame, room for the pins. */
const PAD = 20;
