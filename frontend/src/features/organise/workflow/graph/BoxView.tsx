import { memo } from 'react';
import { Handle, Position, type Node, type NodeProps } from '@xyflow/react';
import { BOX } from '../../flow/box';
import flow from '../../flow/box.module.css';
import { Ears, Pin } from '../../flow/Canvas';
import { usePinsMeasured } from '../../flow/use-pins-measured';
import type { Warning } from '../draft/pins';
import { useActions } from './actions';
import { LINK_IN, LINK_OUT } from './ends';
import { FedInputs } from './FedInputs';
import classes from './graph.module.css';
import { Head } from './Head';
import { NOTICE_MS } from './notice';
import { PortRow, ProblemMark } from './PortRow';
import type { BoxData, RowView } from './view';

export type BoxNode = Node<BoxData, 'box'>;

/**
 * A problem pinned to a row is said at that row while the box is open, so
 * the line then only shows it.
 */
function WarningLine({ warning, rows }: { warning: Warning; rows: RowView[] }) {
  const repeated =
    warning.kind === 'problem' &&
    rows.some((row) => row.problems.includes(warning.problem));
  return (
    <p
      className={`${flow.line} ${flow.headProblem}`}
      aria-hidden={repeated || undefined}
    >
      {warning.kind === 'problem' ? (
        <ProblemMark problem={warning.problem} />
      ) : (
        `${warning.version} is out`
      )}
    </p>
  );
}

/**
 * A closed box's pin each side, where every wire to or from it meets it. The
 * left takes a wire, as the box does; the right gives one from a box with one
 * output. One with several starts nothing, so a click there is a click on the
 * box, which opens it to choose which.
 */
function Pins({ pins, colour }: Pick<BoxData, 'pins' | 'colour'>) {
  const { readOnly } = useActions();
  return (
    <>
      {pins.left && (
        <Pin side="left" id="in:*" top={BOX.pin} colour={colour} live={!readOnly} />
      )}
      {pins.right && (
        <Pin
          side="right"
          id="out:*"
          top={BOX.pin}
          colour={colour}
          live={!readOnly && pins.single}
        />
      )}
    </>
  );
}

/** Where links meet a step: one is dragged from its foot, and ends at its top. */
function LinkEnds() {
  const { readOnly } = useActions();
  return (
    <>
      <Handle
        type="target"
        position={Position.Top}
        id={LINK_IN}
        className={classes.linkEnd}
        isConnectable={false}
      />
      <Handle
        type="source"
        position={Position.Bottom}
        id={LINK_OUT}
        className={readOnly ? classes.linkEnd : classes.linkHandle}
        title={readOnly ? undefined : 'Drag to another step to link them'}
        isConnectable={!readOnly}
      />
    </>
  );
}

/**
 * Over the box's own title, which holds no port, growing upwards when it is
 * longer, so it covers no port; the refused port keeps its mark.
 */
function Refusal({ reason }: { reason: string }) {
  return (
    <p
      className={classes.notice}
      role="alert"
      style={{
        bottom: `calc(100% - ${String(BOX.head)}px)`,
        minHeight: BOX.head,
        animationDuration: `${String(NOTICE_MS)}ms`,
      }}
    >
      {reason}
    </p>
  );
}

/** What opens the workflow the step at `step` runs. */
function Foot({ step, title }: { step: number; title: string }) {
  const { openBox } = useActions();
  return (
    <button
      type="button"
      className={`${classes.foot} nodrag nopan`}
      aria-label={`Open ${title}`}
      onClick={() => openBox(step)}
    >
      Open ›
    </button>
  );
}

function dropWord(drop: BoxData['drop']) {
  if (drop === null) return undefined;
  return drop.refused === null ? 'offered' : 'refused';
}

export const BoxView = memo(function BoxView({ data }: NodeProps<BoxNode>) {
  const { step, colour, rows } = data;
  usePinsMeasured(data.key, data.open ? rows : data.pins);
  return (
    <>
      {data.stacked && <Ears colour={colour} />}
      <div
        className={flow.box}
        data-kind={data.kind}
        data-open={data.open || undefined}
        data-selected={data.selected || undefined}
        data-drop={dropWord(data.drop)}
        title={data.drop?.refused ?? undefined}
        style={{ borderColor: colour }}
        role="group"
        aria-label={data.name}
      >
        <Head box={data.key} head={data.head} open={data.open} />
        <FedInputs box={data} />
        {data.warning !== null && <WarningLine warning={data.warning} rows={rows} />}
        {data.needs !== null && (
          <p className={`${flow.line} ${flow.detail}`}>{data.needs}</p>
        )}
        {!data.open && <Pins pins={data.pins} colour={colour} />}
        {data.kind === 'step' && <LinkEnds />}
        {rows.map((row) => (
          <PortRow
            key={`${row.side} ${row.port}`}
            box={data.key}
            row={row}
            colour={colour}
          />
        ))}
        {data.stacked && step !== null && <Foot step={step} title={data.head.title} />}
        {data.notice !== null && (
          <Refusal key={data.notice.count} reason={data.notice.reason} />
        )}
      </div>
    </>
  );
});
