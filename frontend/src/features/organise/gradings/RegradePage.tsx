import { useParams } from 'react-router';
import { $api, queryView } from '@/api/query';
import type { LeaderboardDiff as Diff, SubmissionChange as Change } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Page, PageHeader } from '@/ui/Page';
import { Loaded } from '@/ui/feedback/Loaded';
import { ShownValue } from '@/ui/number/ShownValue';
import { MISSING } from '@/ui/number/words';
import { useContestParams } from '@/lib/route-params';
import { readWhile } from '@/lib/unfinished';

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
    $api.useQuery(
      'get',
      READ,
      { params: { path: { org, contest, task, regrade } } },
      {
        refetchInterval: ({ state: { data } }) =>
          readWhile(data !== undefined && data.running > 0),
      },
    ),
  );
  return (
    <Loaded view={view}>
      {(data) => {
        const leaderboards = data.leaderboards;
        return (
          <Page>
            <PageHeader title="Regrade" />
            {data.running > 0 && (
              <BodyText tone="secondary">{`${String(data.running)} still running.`}</BodyText>
            )}
            {data.failed > 0 && (
              <BodyText>{`${String(data.failed)} failed on Unicon’s side.`}</BodyText>
            )}
            {data.unread > 0 && (
              <BodyText tone="secondary">{`${String(data.unread)} cannot be compared.`}</BodyText>
            )}
            {leaderboards !== null && leaderboards.length === 0 && (
              <BodyText tone="secondary">No leaderboard reads this task.</BodyText>
            )}
            {leaderboards !== null &&
              leaderboards.map((leaderboard) => (
                <LeaderboardDiff
                  key={leaderboard.leaderboard}
                  leaderboard={leaderboard}
                />
              ))}
            <Changes changed={data.changed} more={data.more_changed} />
          </Page>
        );
      }}
    </Loaded>
  );
}

function LeaderboardDiff({ leaderboard }: { leaderboard: Diff }) {
  if (leaderboard.unread) {
    return <BodyText>{leaderboard.title} cannot be compared.</BodyText>;
  }
  return (
    <table aria-label={leaderboard.title}>
      <caption>{leaderboard.title}</caption>
      <tbody>
        {leaderboard.rows.map((row) => (
          <tr key={row.contestant.id}>
            <td>{row.contestant.name === '' ? MISSING : row.contestant.name}</td>
            <td>
              {moved(row.place_before, row.place_after)}
              {row.regrading.length > 0 ? ' regrading' : ''}
            </td>
            {row.cells.map((cell) => {
              const decimals = leaderboard.headers.find(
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

function Changes({ changed, more }: { changed: Change[]; more: number }) {
  if (changed.length === 0 && more === 0) return null;
  return (
    <ul aria-label="Changed submissions">
      {changed.map((item) => (
        <li key={item.grading}>
          {`Submission ${String(item.number)} by ${item.contestant.name === '' ? MISSING : item.contestant.name}`}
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
