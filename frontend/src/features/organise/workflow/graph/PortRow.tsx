import { memo } from 'react';
import type { DefinitionProblem } from '@/api/schema';
import { ActionMenu } from '@/ui/ActionMenu';
import { GEOMETRY } from '../../flow/graph';
import { Pin } from '../../flow/Canvas';
import flow from '../../flow/box.module.css';
import { useActions } from './actions';
import classes from './graph.module.css';
import type { RowView } from './view';

/** A problem's mark, read out as its message, with the message beside it. */
export function ProblemMark({ problem }: { problem: DefinitionProblem }) {
  return (
    <>
      <span
        className={flow.problem}
        role="note"
        aria-label={problem.message}
        title={problem.message}
      >
        !
      </span>
      <span className={classes.problemBeside} aria-hidden>
        {problem.message}
      </span>
    </>
  );
}

export const PortRow = memo(function PortRow({
  box,
  row,
  colour,
}: {
  box: string;
  row: RowView;
  colour: string;
}) {
  const actions = useActions();
  const { port, side, problems } = row;
  const first = problems[0];
  // Nothing is dropped on a version, so its row stays empty.
  if (row.isNew && actions.readOnly) return null;
  return (
    <div
      className={classes.row}
      data-side={side}
      data-output={row.output || undefined}
      data-first-output={row.firstOutput || undefined}
      data-offered={row.offered || undefined}
      data-refused={row.refused !== null || undefined}
      style={{ top: row.top, height: GEOMETRY.row }}
      title={row.title}
    >
      <Pin
        side={side}
        id={`${side === 'left' ? 'in' : 'out'}:${port}`}
        className={classes.handle}
        colour={colour}
        live={!actions.readOnly}
      />
      {row.isNew ? (
        <span className={classes.drop}>
          Drop a step’s output here to make it an output
        </span>
      ) : (
        <>
          {row.label === null ? (
            <span className={classes.port}>{row.name}</span>
          ) : (
            <ActionMenu
              text={row.name}
              label={row.label}
              entries={() => actions.entries(box, port, side)}
              className={classes.port}
            />
          )}
          {row.optional && <span className={classes.optional}>(optional)</span>}
          {first !== undefined ? (
            problems.map((problem) => (
              <ProblemMark key={problem.message} problem={problem} />
            ))
          ) : (
            <span className={classes.said}>{row.said}</span>
          )}
        </>
      )}
      {(row.refused !== null || row.noticed) && (
        <span className={classes.refusedMark} aria-hidden>
          ✕
        </span>
      )}
    </div>
  );
});
