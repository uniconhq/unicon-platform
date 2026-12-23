import { useMemo, useState, type ComponentProps, type ReactNode } from 'react';
import { Card } from '@/ui/Card';
import { BodyText } from '@/ui/BodyText';
import { CardGraph } from '../flow/CardGraph';
import { SMALL, TASK_PALETTE } from '../flow/graph';
import { FormulaLine } from './FormulaLine';
import { FormulaTiles } from './FormulaTiles';
import { flowOf, type FlowAbout } from './flow';
import { useFormulaTarget } from './target';
import classes from './formula.module.css';

/**
 * One formula, its controls, its tiles while written, and what it reads, as
 * the server's latest check of its line says: kept, dimmed, while the line is
 * being written or does not read.
 */
export function FormulaCard({
  head,
  name,
  names,
  kind,
  ...line
}: ComponentProps<typeof FormulaLine> & {
  head: ReactNode;
  name: string;
  names: ReadonlyMap<string, Omit<FlowAbout, 'name'>>;
  /** What the formula gives, as its card's graph says it. */
  kind: string;
}) {
  const [focused, setFocused] = useState(false);
  const target = useFormulaTarget();
  const scope = useMemo(
    () => ({
      ...line.scope,
      names: line.scope.names.filter(
        (item) => item !== name && line.scope.real?.[item] !== name,
      ),
    }),
    [line.scope, name],
  );
  const answer = line.answer;
  const read = answer !== undefined && answer.tree !== null ? answer.names : null;
  const [last, setLast] = useState<readonly string[]>([]);
  if (read !== null && read !== last) setLast(read);
  const current = answer?.text === line.value && read !== null;
  const flow = flowOf(line.value.trim() === '' ? [] : (read ?? last), names, {
    name,
    kind,
  });
  return (
    <Card>
      <div
        className={classes.card}
        data-formula-card
        data-focused={focused || undefined}
      >
        {head}
        <div
          onFocusCapture={() => setFocused(true)}
          onBlurCapture={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
          }}
        >
          <FormulaLine
            {...line}
            scope={scope}
            placeholder="Type, or click a tile below"
            onFocusLine={(insert) => {
              target.focus(name, insert);
              line.onFocusLine?.(insert);
            }}
          />
          {focused && !line.disabled && (
            <FormulaTiles
              scope={scope}
              names={names}
              catalogue={line.catalogue}
              target={name}
              onInsert={target.insert}
            />
          )}
        </div>
        <div
          className={classes.smallFlow}
          data-stale={(line.value.trim() !== '' && !current) || undefined}
        >
          {flow.wires.length === 0 ? (
            <BodyText size="sm" tone="secondary">
              Reads nothing: it is always the same.
            </BodyText>
          ) : (
            <CardGraph {...flow} selected={null} shape={SMALL} palette={TASK_PALETTE} />
          )}
        </div>
      </div>
    </Card>
  );
}
