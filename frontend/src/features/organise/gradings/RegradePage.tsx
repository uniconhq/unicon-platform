import { useParams } from 'react-router';
import { $api, queryView } from '@/api/query';
import type { components } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Page, PageHeader } from '@/ui/Page';
import { Loaded } from '@/ui/feedback/Loaded';
import { ShownValue } from '@/ui/number/ShownValue';
import { MISSING } from '@/ui/number/words';
import { useContestParams } from '@/lib/route-params';

type Diff = components['schemas']['LeaderboardDiff'];
type Change = components['schemas']['SubmissionChange'];

const READ = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/regrades/{regrade}';

/** One regrade: each leaderboard after it, and how far each row moved. */
export function RegradePage() {
  const { org, contest } = useContestParams();
  const { task, regrade } = useParams();
  if (task === undefined || regrade === undefined) return null;
  return <Regrade org={org} contest={contest} task={task} regrade={regrade} />;
}

function Regrade({
  org,
  contest,
  task,
  regrade,
}: {
  org: string;
  contest: string;
  task: string;
  regrade: string;
}) {
  const view = queryView(
    $api.useQuery('get', READ, { params: { path: { org, contest, task, regrade } } }),
  );
  return (
    <Loaded view={view}>
      {(data) => {
        const boards = data.leaderboards;
        return (
          <Page>
            <PageHeader title="Regrade" />
            {data.running > 0 && (
              <BodyText tone="secondary">{`${String(data.running)} still running.`}</BodyText>
            )}
            {data.unread > 0 && (
              <BodyText tone="secondary">{`${String(data.unread)} cannot be compared.`}</BodyText>
            )}
            {boards !== null && boards.length === 0 && (
              <BodyText tone="secondary">No leaderboard reads this task.</BodyText>
            )}
            {boards !== null &&
              boards.map((board) => (
                <BoardDiff key={board.leaderboard} board={board} />
              ))}
            <Changes changed={data.changed} more={data.more_changed} />
          </Page>
        );
      }}
    </Loaded>
  );
}

function BoardDiff({ board }: { board: Diff }) {
  if (board.unread) {
    return <BodyText>{board.title} cannot be compared.</BodyText>;
  }
  return (
    <table aria-label={board.title}>
      <caption>{board.title}</caption>
      <tbody>
        {board.rows.map((row) => (
          <tr key={row.row.entrant}>
            <td>{row.row.name === '' ? MISSING : row.row.name}</td>
            <td>
              {moved(row.place_before, row.place_after)}
              {row.regrading.length > 0 ? ' regrading' : ''}
            </td>
            {row.cells.map((cell) => {
              const decimals = board.headers.find(
                (header) => header.name === cell.column,
              )?.decimals;
              return (
                <td key={cell.column}>
                  {cell.column}{' '}
                  <BeforeAfter change={cell} decimals={decimals ?? undefined} />
                  {cell.waiting.length > 0 ? ' waiting' : ''}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function moved(before: number | null, after: number | null): string {
  const from = before === null ? MISSING : String(before);
  const to = after === null ? MISSING : String(after);
  return from === to ? `stayed at ${to}` : `moved from ${from} to ${to}`;
}

/** A cell or a value before the regrade and after, each side as every page shows it. */
function BeforeAfter({
  change,
  decimals,
}: {
  change: Pick<
    Change['values'][number],
    | 'before'
    | 'after'
    | 'text_before'
    | 'text_after'
    | 'outcome_before'
    | 'outcome_after'
  >;
  decimals?: number;
}) {
  return (
    <>
      <ShownValue
        number={change.before}
        text={change.text_before}
        outcome={change.outcome_before}
        decimals={decimals}
      />
      {' → '}
      <ShownValue
        number={change.after}
        text={change.text_after}
        outcome={change.outcome_after}
        decimals={decimals}
      />
    </>
  );
}

/** Each submission whose values changed. */
function Changes({ changed, more }: { changed: Change[]; more: number }) {
  if (changed.length === 0 && more === 0) return null;
  return (
    <ul aria-label="Changed submissions">
      {changed.map((item) => (
        <li key={item.number}>
          {`Submission ${String(item.number)}`}
          {item.values.map((value) => (
            <span key={value.name}>
              {` ${value.name} `}
              <BeforeAfter change={value} />
              {value.waiting ? ' waiting' : ''}
            </span>
          ))}
        </li>
      ))}
      {more > 0 && <li>{`${String(more)} more submissions changed.`}</li>}
    </ul>
  );
}
