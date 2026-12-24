import { useParams } from 'react-router';
import { $api, queryView, type QueryView } from '@/api/query';
import type { Leaderboard } from '@/api/schema';
import { useContestParams } from '@/lib/route-params';
import { BodyText } from '@/ui/BodyText';
import { Page, PageHeader } from '@/ui/Page';
import { Loaded } from '@/ui/feedback/Loaded';
import { LeaderboardTable } from '@/ui/leaderboards/table';
import { BySession } from '../BySession';
import { countedSubmissionTo } from '../submit/submission-param';

const POLL_MS = 30_000;

/**
 * A signed-in person reads their own list, which already follows the
 * audience, the freeze and a dropped sort key. The live stream tells no one of
 * another contestant's grading, so the leaderboards are also read again every thirty
 * seconds, stream or not.
 */
export function LeaderboardsPage() {
  const { org, contest } = useContestParams();
  const { leaderboard } = useParams();
  const leaderboards = (signedIn: boolean) =>
    leaderboard === undefined ? (
      <AllLeaderboards org={org} contest={contest} signedIn={signedIn} />
    ) : (
      <OneLeaderboard
        org={org}
        contest={contest}
        leaderboard={leaderboard}
        signedIn={signedIn}
      />
    );
  return <BySession signedIn={leaderboards(true)} visitor={leaderboards(false)} />;
}

function OneLeaderboard({
  org,
  contest,
  leaderboard,
  signedIn,
}: {
  org: string;
  contest: string;
  leaderboard: string;
  signedIn: boolean;
}) {
  const query = $api.useQuery(
    'get',
    signedIn
      ? '/api/v1/orgs/{org}/contests/{contest}/leaderboards/{leaderboard}'
      : '/api/v1/public/contests/{org}/{contest}/leaderboards/{leaderboard}',
    { params: { path: { org, contest, leaderboard } } },
    { refetchInterval: POLL_MS },
  );
  const view = queryView(query);
  return (
    <Leaderboards
      view={view.state === 'ready' ? { ...view, data: [view.data] } : view}
      org={org}
      contest={contest}
    />
  );
}

function AllLeaderboards({
  org,
  contest,
  signedIn,
}: {
  org: string;
  contest: string;
  signedIn: boolean;
}) {
  const query = $api.useQuery(
    'get',
    signedIn
      ? '/api/v1/orgs/{org}/contests/{contest}/leaderboards'
      : '/api/v1/public/contests/{org}/{contest}/leaderboards',
    { params: { path: { org, contest } } },
    { refetchInterval: POLL_MS },
  );
  return <Leaderboards view={queryView(query)} org={org} contest={contest} />;
}

function Leaderboards({
  view,
  org,
  contest,
}: {
  view: QueryView<Leaderboard[]>;
  org: string;
  contest: string;
}) {
  return (
    <Loaded view={view}>
      {(leaderboards) => (
        <Page>
          <PageHeader title="Leaderboards" />
          {leaderboards.length === 0 ? (
            <BodyText tone="secondary">Nothing is on a leaderboard yet.</BodyText>
          ) : (
            leaderboards.map((leaderboard) => (
              <LeaderboardTable
                key={leaderboard.key}
                leaderboard={leaderboard}
                submissionTo={countedSubmissionTo(
                  org,
                  contest,
                  leaderboard.as_organiser,
                )}
              />
            ))
          )}
        </Page>
      )}
    </Loaded>
  );
}
