import { useQuery } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import { Line } from '../shared/Line';
import { announcementsQuery } from '../threads/announcements';
import { contestantsLine, useContestants } from '../contestants/contestants';
import { useInvites } from '../invites/invites';
import { BodyText } from '@/ui/BodyText';
import { PageLink } from '@/ui/PageLink';
import { contestSectionPath } from '@/lib/sections';
import { FAILED_SEARCH } from '../gradings/feed';
import { useQueue } from '../gradings/queue-depth';
import shared from '../shared/organise.module.css';
import { Loaded } from '@/ui/feedback/Loaded';
import { counted } from '@/lib/counted';
import { useContestSettings, waysOf } from '../shared/contest-settings';
import { FreezeLine } from './FreezeLine';
import { AnnouncementsLine } from '../threads/AnnouncementsLine';

type Path = { org: string; contest: string };

export function ContestantsCard({ path }: { path: Path }) {
  return (
    <Line
      view={queryView(useContestants(path.org, path.contest))}
      say={contestantsLine}
    />
  );
}

export function EntryCard({ path }: { path: Path }) {
  const settings = useContestSettings(path.org, path.contest);
  const invites = useInvites({ kind: 'contest', ...path }).data ?? [];
  const waiting = invites.filter(
    (invite) =>
      (invite.grants === 'contestant' || invite.grants === 'member') &&
      invite.status === 'pending' &&
      !invite.expired,
  ).length;
  return (
    <Loaded view={settings} compact>
      {(read) => {
        if (read === null)
          return <BodyText>The contest’s settings cannot be read.</BodyText>;
        const ways = waysOf(read);
        const named = ways.map((way) =>
          way.kind === 'invite'
            ? 'invites'
            : way.name.trim() === ''
              ? 'a sign-up'
              : `sign-up “${way.name.trim()}”`,
        );
        const line =
          ways.length === 0
            ? 'Nobody can register, since there is no way in.'
            : `${counted(ways.length, 'way')} in: ${named.join(', ')}.`;
        return (
          <BodyText>
            {line}
            {waiting > 0 &&
              ` ${counted(waiting, 'invite waits', 'invites wait')} to be accepted.`}
          </BodyText>
        );
      }}
    </Loaded>
  );
}

/** Nothing while none has failed, or while the count cannot be read. */
export function FailedGradings({ path }: { path: Path }) {
  const failed = useQueue(path).data?.failed ?? 0;
  if (failed === 0) return null;
  return (
    <section className={shared.panel} aria-label="Failed gradings">
      <BodyText>{counted(failed, 'grading')} failed on Unicon&apos;s side.</BodyText>
      <BodyText tone="secondary">
        Unicon tries a failed grading again once by itself. If that fails too, it waits
        for you to retry or cancel it; meanwhile its contestant sees &ldquo;Grading
        delayed&rdquo;.
      </BodyText>
      <PageLink
        to={`${contestSectionPath(path.org, path.contest, 'gradings')}?${FAILED_SEARCH}`}
      >
        Show the failed gradings
      </PageLink>
    </section>
  );
}

export function GradingsCard({ path }: { path: Path }) {
  const view = queryView(useQueue(path));
  return (
    <Line
      view={view}
      say={({ queued, dispatched }) =>
        queued === 0 && dispatched === 0
          ? 'Nothing is waiting to be graded.'
          : dispatched === 0
            ? `${String(queued)} waiting to be graded.`
            : `${String(queued + dispatched)} waiting to be graded, ${String(dispatched)} of them sent to a machine.`
      }
    />
  );
}

export function LeaderboardsCard({ path }: { path: Path }) {
  return (
    <div data-contest={`${path.org}/${path.contest}`}>
      <FreezeLine path={path} />
    </div>
  );
}

export function AnnouncementsCard({ path }: { path: Path }) {
  return (
    <AnnouncementsLine
      view={queryView(useQuery(announcementsQuery({ kind: 'contest', ...path })))}
    />
  );
}

export function QuestionsCard({ path }: { path: Path }) {
  const view = queryView(
    $api.useQuery('get', '/api/v1/orgs/{org}/contests/{contest}/organise/questions', {
      params: { path },
    }),
  );
  return (
    <Line
      view={view}
      say={(questions) => {
        const open = questions.filter((one) => !one.answered && !one.closed).length;
        if (questions.length === 0) return 'Nobody has asked anything yet.';
        return open === 0
          ? `All ${String(questions.length)} answered.`
          : `${counted(open, 'question waits', 'questions wait')} for an answer, of ${String(questions.length)}.`;
      }}
    />
  );
}
