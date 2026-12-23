import { useState } from 'react';
import type { Catalogue } from '../catalogue';
import { addLink } from '../draft/edit';
import type { Draft } from '../draft/use-workflow-draft';
import {
  connected,
  landing,
  lifted,
  type PortTarget,
  type Target,
} from '../draft/wiring';
import type { Values } from '../../shared/values';
import type { Drop } from '../graph/ends';
import type { Wiring } from '../graph/Graph';
import { useNotice } from '../graph/notice';
import type { Ref } from '../model';
import type { Selected } from '../selection';
import { portEntries, portLabel } from './port-menu';

/** What a wire, a link or a port's menu does to the draft. */
export function useWiring(
  draft: Draft,
  catalogue: Catalogue,
  select: (next: Selected) => void,
): Wiring {
  const { workflow, edit } = draft;
  const [dragging, setDragging] = useState<Ref | null>(null);
  const { notice, show, clear } = useNotice(workflow);

  const refusal = (source: Ref, target: Target) => {
    const found = landing(workflow, catalogue, source, target);
    return 'refused' in found ? found.refused : null;
  };

  /** Edits the draft with where the wire lands, or says at the box why it can't. */
  const land = (
    source: Ref,
    { target, box, port }: Drop,
    apply: (values: Values, to: PortTarget) => Values,
  ) => {
    const found = landing(workflow, catalogue, source, target);
    if ('to' in found) edit((values) => apply(values, found.to));
    else show({ box, port: found.port ?? port, reason: found.refused });
  };

  const connect = (source: Ref, drop: Drop) =>
    land(source, drop, (values, to) => connected(values, catalogue, source, to));

  return {
    dragging,
    notice,
    refusal,
    label: (box, port, side) => portLabel(draft, box, port, side),
    entries: (box, port, side) =>
      portEntries({ draft, catalogue, refusal, connect, select }, box, port, side),
    onDrag: (source) => {
      // Starting another wire puts the last refusal away.
      if (source !== null) clear();
      setDragging(source);
    },
    onConnect: connect,
    onLift: (source, from, drop) => {
      if (drop === null)
        edit((values) => lifted(values, catalogue, source, from, null));
      else
        land(source, drop, (values, to) => lifted(values, catalogue, source, from, to));
    },
    onLink: (from, to) => edit((values) => addLink(values, from, to)),
  };
}
