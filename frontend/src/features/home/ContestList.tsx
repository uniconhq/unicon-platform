import { $api, queryView, type QueryView } from '@/api/query';
import type { ContestSummary } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { PageLink } from '@/ui/PageLink';
import { SectionTitle } from '@/ui/SectionTitle';
import { Loaded } from '@/ui/feedback/Loaded';
import { contestHomePath } from '@/lib/contest-paths';
import { formatDateTime } from '@/lib/time';
import classes from './HomePage.module.css';

type Status = NonNullable<ContestSummary['status']>;

type Listed = {
  where: { org: string; contest: string };
  name: string;
  start: string;
  end: string;
  status?: Status | null;
};

const STATUS: Record<Status, string> = {
  pending: 'Registration waiting for approval',
  approved: 'Registered',
  rejected: 'Registration not accepted',
  withdrawn: 'Withdrawn',
  removed: 'Removed by the organisers',
};

function Contests({ label, contests }: { label: string; contests: Listed[] }) {
  if (contests.length === 0) {
    return <BodyText tone="secondary">There are no contests to show yet.</BodyText>;
  }
  return (
    <ul className={classes.contests} aria-label={label}>
      {contests.map((contest) => (
        <li
          key={`${contest.where.org}/${contest.where.contest}`}
          className={classes.contest}
        >
          <PageLink to={contestHomePath(contest.where.org, contest.where.contest)}>
            {contest.name}
          </PageLink>
          <BodyText tone="secondary">
            {formatDateTime(contest.start)} – {formatDateTime(contest.end)}
            {contest.status && ` · ${STATUS[contest.status]}`}
          </BodyText>
        </li>
      ))}
    </ul>
  );
}

function ContestSection({ title, view }: { title: string; view: QueryView<Listed[]> }) {
  return (
    <section className={classes.section}>
      <SectionTitle>{title}</SectionTitle>
      <Loaded view={view} rows={2}>
        {(contests) => <Contests label={title} contests={contests} />}
      </Loaded>
    </section>
  );
}

/** The contests whose visibility is everyone, read with no session. */
export function PublicContests() {
  const view = queryView($api.useQuery('get', '/api/v1/public/contests'));
  return <ContestSection title="Public contests" view={view} />;
}

export function MyContests() {
  const view = queryView($api.useQuery('get', '/api/v1/contests'));
  return <ContestSection title="Contests" view={view} />;
}
