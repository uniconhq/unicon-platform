import { Stack } from '@mantine/core';
import type { Counted, Header, Leaderboard } from '@/api/schema';
import { formatExact } from '@/lib/exact';
import { formatDateTime } from '@/lib/time';
import { BodyText } from '@/ui/BodyText';
import { PageLink } from '@/ui/PageLink';
import { ShownValue } from '@/ui/number/ShownValue';
import { MISSING } from '@/ui/number/words';
import tableClasses from '../table.module.css';
import classes from './table.module.css';

/**
 * One leaderboard as the caller is shown it. Places are the server's,
 * shared by ties. Bounds and a self-reported mark sit on the header. A cell
 * links the submissions it counted, and those still being checked, when
 * the caller is given them.
 */
export function LeaderboardTable({
  leaderboard,
  submissionTo,
  titleTo,
}: {
  leaderboard: Leaderboard;
  titleTo?: string;
  /** The address of one counted submission of a row's contestant, when the caller can
   * open it. */
  submissionTo?: (task: string, number: number, contestant: string) => string;
}) {
  const partial = isPartial(leaderboard);
  return (
    <Stack gap={8}>
      <div className={tableClasses.scroll}>
        <table
          className={classes.table}
          aria-label={leaderboard.title || leaderboard.key}
        >
          <caption className={classes.caption}>
            {titleTo === undefined ? (
              leaderboard.title || leaderboard.key
            ) : (
              <PageLink to={titleTo}>{leaderboard.title || leaderboard.key}</PageLink>
            )}
          </caption>
          <thead>
            <tr>
              <th>Place</th>
              <th>Contestant</th>
              {leaderboard.headers.map((header) => (
                <th key={header.name}>
                  {header.name}
                  <HeaderNotes header={header} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {leaderboard.rows.map((row) => (
              <tr key={row.contestant.id}>
                <td>{row.place === null ? MISSING : String(row.place)}</td>
                <td>
                  {row.contestant.name === '' ? MISSING : row.contestant.name}
                  {row.frozen > 0 ? ` ${String(row.frozen)} since the freeze` : ''}
                  {row.grading !== null && row.grading > 0
                    ? ` ${String(row.grading)} grading`
                    : ''}
                </td>
                {leaderboard.headers.map((header) => {
                  const cell = row.cells.find((item) => item.column === header.name);
                  return (
                    <td key={header.name}>
                      <ShownValue
                        number={cell?.number ?? null}
                        text={cell?.text}
                        outcome={cell?.outcome}
                        hidden={cell?.hidden ?? false}
                        decimals={header.decimals ?? undefined}
                      />
                      <CountedLinks
                        counted={cell?.counted ?? null}
                        contestant={row.contestant.id}
                        submissionTo={submissionTo}
                      />
                      <CountedLinks
                        counted={cell?.waiting ?? null}
                        contestant={row.contestant.id}
                        submissionTo={submissionTo}
                        waiting
                      />
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {partial && <BodyText>The order is partial.</BodyText>}
      {leaderboard.frozen_from !== null && (
        <BodyText>Frozen since {formatDateTime(leaderboard.frozen_from)}.</BodyText>
      )}
      {leaderboard.rows.length === 0 && <BodyText tone="secondary">No rows.</BodyText>}
    </Stack>
  );
}

/**
 * Whether the rows are ordered without a sort key the caller is not given.
 * The server gives no places then, and may not say which key it is. A row with
 * no number to sort by has no place either, nor has the caller's own row alone.
 */
function isPartial({ audience, as_organiser, dropped, rows, sort }: Leaderboard) {
  if (dropped.length > 0) return true;
  if (audience.rows === 'own' && !as_organiser) return false;
  const keys = new Set(sort.map((key) => key.column));
  return rows.some(
    (row) =>
      row.place === null &&
      row.cells.some((cell) => keys.has(cell.column) && cell.number !== null),
  );
}

/** Bounds, which the server tells organisers alone, and a self-reported mark. */
function HeaderNotes({ header }: { header: Header }) {
  const bounds = [
    header.at_least === null ? null : `at least ${formatExact(header.at_least)}`,
    header.at_most === null ? null : `at most ${formatExact(header.at_most)}`,
  ].filter((item) => item !== null);
  return (
    <>
      {bounds.length > 0 && <span className={classes.note}>{bounds.join(', ')}</span>}
      {header.self_reported.length > 0 && (
        <span className={classes.note}>Self-reported</span>
      )}
    </>
  );
}

function CountedLinks({
  counted,
  contestant,
  submissionTo,
  waiting = false,
}: {
  counted: Counted[] | null;
  contestant: string;
  submissionTo?: (task: string, number: number, contestant: string) => string;
  waiting?: boolean;
}) {
  if (counted === null || counted.length === 0 || submissionTo === undefined)
    return null;
  return (
    <span className={classes.links}>
      {counted.map((item) => (
        <PageLink
          key={`${item.task}:${String(item.number)}`}
          to={submissionTo(item.task, item.number, contestant)}
        >
          {waiting
            ? `Submission ${String(item.number)}, being checked`
            : `Submission ${String(item.number)}`}
        </PageLink>
      ))}
    </span>
  );
}
