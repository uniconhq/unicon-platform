import { useMemo, useRef, type RefObject } from 'react';
import type { Edge, FinalConnectionState, ReactFlowProps } from '@xyflow/react';
import type { Ref } from '../model';
import type { Drawing } from './drawing';
import {
  LINK_IN,
  LINK_OUT,
  handlePort,
  sourceAt,
  targetAt,
  targetOf,
  type Drop,
} from './ends';
import type { Box } from './layout';

/** What a drag on the graph does, each told once it ends. */
export type Drags = {
  /** A wire from `source` is dragged; null once it is put down. */
  onDrag: (source: Ref | null) => void;
  onConnect: (source: Ref, drop: Drop) => void;
  /** A wire's end is lifted off the step port `from` and dropped, or put down on nothing. */
  onLift: (
    source: Ref,
    from: { step: number; port: string },
    drop: Drop | null,
  ) => void;
  /** One step is linked to another, by their ids. */
  onLink: (from: string, to: string) => void;
};

/** A drag's end, and the boxes and steps it is on. */
type Drag = Drags & { drawing: Drawing };

type Handlers = Pick<
  ReactFlowProps,
  'onConnectStart' | 'onConnectEnd' | 'onReconnectStart' | 'onReconnectEnd'
>;

/** What is being dragged, from its start to its end. */
type Held =
  | { kind: 'link'; from: string }
  // React Flow tells the connect handlers of a lifted wire too, between the
  // reconnect's start and its end.
  | { kind: 'lifted'; source: Ref; from: { step: number; port: string } }
  | { kind: 'wire'; source: Ref; box: string };

function boxAt({ drawing }: Drag, key: string | null | undefined): Box | undefined {
  return drawing.layout.boxes.find((box) => box.key === key);
}

function boxUnder(event: MouseEvent | TouchEvent): string | undefined {
  const point = 'changedTouches' in event ? event.changedTouches[0] : event;
  return point === undefined
    ? undefined
    : document
        .elementFromPoint(point.clientX, point.clientY)
        ?.closest<HTMLElement>('.react-flow__node[data-id]')?.dataset.id;
}

/**
 * Where a wire dragged from the box `from` was put down: on a port's handle,
 * a closed box's pin or the closed box itself; `'box'` for a box that takes
 * nothing so; null for nothing.
 */
function dropOf(
  drag: Drag,
  event: MouseEvent | TouchEvent,
  { toHandle: handle }: FinalConnectionState,
  from: string,
): Drop | 'box' | null {
  // React Flow gives the handle nearest the drop, even the hidden one a link
  // ends at, which is no port: a drop there is one on the box.
  if (handle?.type === 'target' && handle.id && handle.id !== LINK_IN) {
    const box = boxAt(drag, handle.nodeId);
    if (box === undefined || box.key === from) return 'box';
    const port = handlePort(box, handle.id);
    const target = port === null ? targetOf(box) : targetAt(box, port);
    return target === null ? 'box' : { target, box: box.key, port: port ?? '*' };
  }
  const box = boxAt(drag, boxUnder(event));
  if (box === undefined) return null;
  const target = box.open || box.key === from ? null : targetOf(box);
  return target === null ? 'box' : { target, box: box.key, port: '*' };
}

/** The handlers React Flow is given, the same for as long as the graph is drawn. */
export function useWireDrags(latest: RefObject<Drag | null>): Handlers {
  const held = useRef<Held | null>(null);
  return useMemo(
    () => ({
      onConnectStart: (_, { nodeId, handleId, handleType }) => {
        const drag = latest.current;
        if (drag === null || nodeId === null || handleId === null) return;
        if (handleId === LINK_OUT) {
          held.current = { kind: 'link', from: nodeId };
          return;
        }
        if (held.current?.kind === 'lifted') {
          drag.onDrag(held.current.source);
          return;
        }
        const box = boxAt(drag, nodeId);
        const port = box && handlePort(box, handleId);
        const source =
          box && port && handleType === 'source'
            ? sourceAt(box, port, drag.drawing.workflow)
            : null;
        held.current = source && { kind: 'wire', source, box: nodeId };
        drag.onDrag(source);
      },
      onConnectEnd: (event, state) => {
        const drag = latest.current;
        const now = held.current;
        if (drag === null) return;
        drag.onDrag(null);
        if (now === null || now.kind === 'lifted') return;
        held.current = null;
        if (now.kind === 'wire') {
          const drop = dropOf(drag, event, state, now.box);
          if (drop !== null && drop !== 'box') drag.onConnect(now.source, drop);
          return;
        }
        const step = (key: string | undefined) =>
          drag.drawing.workflow.steps[boxAt(drag, key)?.step ?? -1]?.id;
        const from = step(now.from);
        const onto = step(state.toHandle?.nodeId ?? boxUnder(event));
        if (from !== undefined && onto !== undefined && from !== onto)
          drag.onLink(from, onto);
      },
      onReconnectStart: (_, edge: Edge) => {
        const drag = latest.current;
        const wire = drag?.drawing.layout.wires.find((found) => found.key === edge.id);
        if (drag === null || wire === undefined) return;
        const from = boxAt(drag, wire.from.box);
        const step = boxAt(drag, wire.to.box)?.step ?? null;
        const source = from && sourceAt(from, wire.from.port, drag.drawing.workflow);
        if (source && step !== null)
          held.current = { kind: 'lifted', source, from: { step, port: wire.to.port } };
      },
      onReconnectEnd: (event, edge: Edge, _, state) => {
        const now = held.current;
        held.current = null;
        if (latest.current === null || now?.kind !== 'lifted') return;
        const drop = dropOf(latest.current, event, state, edge.source);
        if (drop !== 'box') latest.current.onLift(now.source, now.from, drop);
      },
    }),
    [latest],
  );
}
