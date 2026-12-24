import { memo, useState, type ReactNode, type Ref } from 'react';
import {
  BaseEdge,
  Handle,
  Position,
  ReactFlow,
  applyNodeChanges,
  type Edge,
  type EdgeProps,
  type Node,
  type ReactFlowProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useKept } from '@/lib/use-kept';
import { BOX_PROPERTIES } from './box';
import flow from './box.module.css';
import { wirePath, type Point } from './graph';

/** `nodes`, each with the size it was last measured at, as `sized` holds it. */
function withSizes<N extends Node>(nodes: N[], sized: N[]): N[] {
  const sizes = new Map(sized.map((node) => [node.id, node.measured]));
  return nodes.map((node) => ({ ...node, measured: sizes.get(node.id) }));
}

/**
 * A graph at its actual size, never scaled, sliding sideways inside its
 * frame. The wheel alone scrolls the page, as anywhere else, since a graph
 * that took it would trap the page under it. React Flow only draws and drags
 * here: where everything stands is worked out before, so its viewport is
 * fixed, with no zoom and no pan of its own, and no node can be dragged.
 * It is given back the sizes it measures: a node that changes without one
 * loses its pins and their wires until it is measured again, and a wire
 * dropped meanwhile lands on nothing.
 */
export function Canvas<N extends Node, E extends Edge>({
  width,
  height,
  pad,
  className,
  frame,
  nodes,
  ...drawn
}: {
  width: number;
  height: number;
  /** Space around the graph, room for the handles. */
  pad: number;
  /** Of what holds the graph, inside the frame. */
  className?: string;
  frame?: Ref<HTMLDivElement>;
  nodes: N[];
} & Omit<
  ReactFlowProps<N, E>,
  'width' | 'height' | 'className' | 'nodes' | 'onNodesChange'
>) {
  const [sized, setSized] = useState<N[]>([]);
  // Kept where equal to the last draw, so React Flow draws again only what changed.
  const kept = useKept(withSizes(nodes, sized));
  return (
    <div className={flow.frame} ref={frame} style={BOX_PROPERTIES}>
      <div
        className={className}
        style={{ width: width + 2 * pad, height: height + 2 * pad }}
      >
        <ReactFlow
          nodesDraggable={false}
          elementsSelectable={false}
          defaultViewport={{ x: pad, y: pad, zoom: 1 }}
          minZoom={1}
          maxZoom={1}
          panOnDrag={false}
          // The frame scrolls; the graph never pans, on Space or a drag.
          panActivationKeyCode={null}
          panOnScroll={false}
          zoomOnScroll={false}
          zoomOnPinch={false}
          zoomOnDoubleClick={false}
          preventScrolling={false}
          autoPanOnConnect={false}
          autoPanOnNodeFocus={false}
          proOptions={PRO_OPTIONS}
          nodes={kept}
          onNodesChange={(changes) =>
            setSized((last) => applyNodeChanges(changes, withSizes(nodes, last)))
          }
          {...drawn}
        />
      </div>
    </div>
  );
}

const PRO_OPTIONS = { hideAttribution: true };

/** What stands behind a workflow box's face, so it reads as a stack. */
export function Ears({ colour }: { colour: string }) {
  return (
    <>
      <span
        className={flow.ear}
        style={{ top: 0, left: 16, right: 16, borderColor: colour }}
        aria-hidden
      />
      <span
        className={flow.ear}
        style={{ top: 6, left: 8, right: 8, borderColor: colour }}
        aria-hidden
      />
    </>
  );
}

/** Where wires meet a box: on its left they come in, on its right they leave. */
export function Pin({
  side,
  id,
  className = flow.pin,
  top,
  colour,
  live = false,
}: {
  side: 'left' | 'right';
  id: string;
  className?: string;
  /** Left out, its middle. */
  top?: number;
  colour: string;
  /** Whether a wire can be dragged from it or put down on it. */
  live?: boolean;
}) {
  return (
    <Handle
      type={side === 'left' ? 'target' : 'source'}
      position={side === 'left' ? Position.Left : Position.Right}
      id={id}
      className={className}
      style={{ top, background: colour }}
      isConnectable={live}
      isConnectableStart={live && side === 'right'}
      isConnectableEnd={live && side === 'left'}
    />
  );
}

export type WireEdge = Edge<
  { points: Point[]; colour: string; marked: boolean; dimmed: boolean; label?: string },
  'wire'
>;

export const WireView = memo(function WireView({
  data,
}: EdgeProps<WireEdge>): ReactNode {
  if (data === undefined) return null;
  const [first] = data.points;
  const last = data.points.at(-1);
  return (
    <>
      <BaseEdge
        path={wirePath(data.points)}
        style={{
          stroke: data.colour,
          strokeWidth: data.marked ? 3 : 2,
          opacity: data.dimmed ? 0.2 : 1,
        }}
      />
      {data.label !== undefined && first !== undefined && last !== undefined && (
        <text
          x={(first.x + last.x) / 2}
          y={first.y - 6}
          textAnchor="middle"
          fill={data.colour}
          fontSize={10}
        >
          {data.label}
        </text>
      )}
    </>
  );
});
