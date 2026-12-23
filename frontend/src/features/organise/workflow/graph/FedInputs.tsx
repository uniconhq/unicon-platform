import { Popout } from '@/ui/Popout';
import { counted } from '@/lib/counted';
import { BOX, BOX_PROPERTIES } from '../../flow/box';
import flow from '../../flow/box.module.css';
import { GEOMETRY, WORKFLOW_PALETTE } from '../../flow/graph';
import { useActions } from './actions';
import classes from './graph.module.css';
import { Head } from './Head';
import type { BoxData, Fed, RowView } from './view';

/** Between two boxes a tab pops out, and round them on its card. */
const PEEK_SPACE = 12;

/** How far down a box's face its pin stands, from the top of its room. */
const PIN_AT = BOX.stack + BOX.border + BOX.pin;

/**
 * The tab on a box's left that stands for the inputs and files it reads
 * while they are not drawn. With no room on the left, they pop out on the
 * right, wired back to the tab.
 */
function FedTab({ fed, box }: { fed: Fed[]; box: string }) {
  const tops = fed.map((_, at) =>
    fed.slice(0, at).reduce((sum, each) => sum + each.height + PEEK_SPACE, 0),
  );
  const height =
    fed.reduce((sum, each) => sum + each.height, 0) + PEEK_SPACE * (fed.length - 1);
  const end = height / 2;
  return (
    <Popout
      label={`${counted(fed.length, 'input')} of ${box}`}
      className={`${classes.fedTab} nodrag nopan`}
      style={{
        background: fed.some((each) => each.kind === 'input')
          ? WORKFLOW_PALETTE.input
          : WORKFLOW_PALETTE.file,
      }}
      button={counted(fed.length, 'input')}
      position="left"
      width="max-content"
      bare
    >
      {(close, placed) => {
        const right = placed.startsWith('right');
        // The tab's end of each wire, and its box's.
        const [tab, pin] = right ? [0, BOX.gap] : [BOX.gap, 0];
        const mid = BOX.gap / 2;
        return (
          // Out of the graph's frame, it takes the boxes' sizes itself.
          <div
            className={classes.peek}
            data-side={right ? 'right' : 'left'}
            style={{
              ...BOX_PROPERTIES,
              height,
              padding: right
                ? `${String(PEEK_SPACE)}px ${String(PEEK_SPACE)}px ${String(PEEK_SPACE)}px 0`
                : `${String(PEEK_SPACE)}px 0 ${String(PEEK_SPACE)}px ${String(PEEK_SPACE)}px`,
            }}
          >
            <div className={classes.peekBoxes}>
              {fed.map((each) => (
                <div
                  key={each.key}
                  style={{ height: each.height }}
                  onClickCapture={close}
                >
                  <div
                    className={flow.box}
                    data-kind={each.kind}
                    style={{ borderColor: each.colour }}
                    role="group"
                    aria-label={each.name}
                  >
                    <Head box={each.key} head={each.head} open={false} />
                  </div>
                </div>
              ))}
            </div>
            <svg
              width={BOX.gap}
              height={height}
              className={classes.peekWires}
              aria-hidden
            >
              {fed.map((each, at) => {
                const y = (tops[at] ?? 0) + PIN_AT;
                return (
                  <g key={each.key}>
                    <path
                      d={`M ${String(pin)} ${String(y)} C ${String(mid)} ${String(y)}, ${String(mid)} ${String(end)}, ${String(tab)} ${String(end)}`}
                      stroke={each.colour}
                      strokeWidth={2}
                      fill="none"
                    />
                    <circle cx={pin} cy={y} r={4} fill={each.colour} />
                    <text
                      x={right ? pin - 8 : pin + 8}
                      y={y - 6}
                      textAnchor={right ? 'end' : 'start'}
                      className={classes.peekLabel}
                    >
                      {each.ports.join(', ')}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        );
      }}
    </Popout>
  );
}

function FedPills({ fed, rows }: { fed: Fed[]; rows: RowView[] }) {
  const actions = useActions();
  return rows.flatMap((row) => {
    const feeding = fed.filter((each) => each.ports.includes(row.port));
    const first = feeding[0];
    if (row.side !== 'left' || first === undefined) return [];
    const names = feeding.map((each) => each.head.title).join(', ');
    return [
      <button
        key={row.port}
        type="button"
        className={`${classes.fedTab} ${classes.fedPill} nodrag nopan`}
        style={{
          top: row.top + GEOMETRY.row / 2,
          background:
            first.kind === 'input' ? WORKFLOW_PALETTE.input : WORKFLOW_PALETTE.file,
        }}
        aria-label={`${names}, read by ${row.port}`}
        onClick={() => actions.select(first.key)}
      >
        {names}
      </button>,
    ];
  });
}

/** The inputs and files a box reads that are not drawn: at each row they feed, or on one tab. */
export function FedInputs({
  box: { fed, open, name, rows },
}: {
  box: Pick<BoxData, 'fed' | 'open' | 'name' | 'rows'>;
}) {
  if (fed.length === 0) return null;
  return open ? <FedPills fed={fed} rows={rows} /> : <FedTab fed={fed} box={name} />;
}
