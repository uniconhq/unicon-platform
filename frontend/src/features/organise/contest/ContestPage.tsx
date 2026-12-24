import type { ReactNode } from 'react';
import { $api } from '@/api/query';
import type { ContestHome } from '@/api/schema';
import { BY_DEVICE, useServerClock } from '@/api/use-server-time';
import { Chip } from '@/ui/Chip';
import { BodyText } from '@/ui/BodyText';
import { CardGrid, HubCard } from '@/ui/HubCard';
import { Page, PageHeader } from '@/ui/Page';
import { PageLink } from '@/ui/PageLink';
import { standingOf, statusLine } from '../shared/contest-state';
import { contestHomePath } from '@/lib/contest-paths';
import { useContestParams } from '@/lib/route-params';
import {
  CONTEST_SECTIONS,
  contestSectionPath,
  type ContestSectionKey,
} from '@/lib/sections';
import { OrganisersLine } from '../people/OrganisersLine';
import {
  AnnouncementsCard,
  LeaderboardsCard,
  ContestantsCard,
  EntryCard,
  FailedGradings,
  GradingsCard,
  QuestionsCard,
} from './ContestCards';
import { RegradeSummaries } from '../gradings/RegradeSummaries';
import { ContestSummary } from './ContestSummary';
import { ContestTasks } from './tasks/ContestTasks';
import { StatusCard } from './StatusCard';

type Path = { org: string; contest: string };

function ContestStatus({ home }: { home: ContestHome }) {
  const { at, measured, byDevice } = useServerClock();
  // Until the clock is measured, where the contest stands is the server's word at the read.
  const now = new Date(measured ? at : Date.parse(home.now));
  const standing = standingOf(home, now);
  return (
    <>
      <span role="timer" aria-label="Contest status">
        <Chip
          tone={standing === 'live' ? 'live' : standing === 'draft' ? 'warn' : 'quiet'}
        >
          {statusLine(home, now, measured)}
        </Chip>
      </span>
      {byDevice && <BodyText tone="secondary">{BY_DEVICE}</BodyText>}
    </>
  );
}

const CARDS: Record<
  Exclude<ContestSectionKey, 'settings'>,
  (props: { path: Path }) => ReactNode
> = {
  entry: EntryCard,
  contestants: ContestantsCard,
  gradings: GradingsCard,
  leaderboards: LeaderboardsCard,
  announcements: AnnouncementsCard,
  questions: QuestionsCard,
  organisers: ({ path }) => <OrganisersLine place={{ kind: 'contest', ...path }} />,
};

/** Each part loads and fails on its own. */
export function ContestPage() {
  const { org, contest } = useContestParams();
  const home = $api.useQuery('get', '/api/v1/orgs/{org}/contests/{contest}/home', {
    params: { path: { org, contest } },
  }).data;

  return (
    <Page>
      <PageHeader
        title={home?.name ?? contest}
        meta={home !== undefined && <ContestStatus home={home} />}
        links={
          <PageLink to={contestHomePath(org, contest)}>View as a contestant</PageLink>
        }
      />
      <FailedGradings path={{ org, contest }} />
      <RegradeSummaries path={{ org, contest }} />
      <StatusCard org={org} contest={contest} />
      <ContestSummary org={org} contest={contest} />
      <ContestTasks org={org} contest={contest} />
      <CardGrid label="The contest's sections">
        {CONTEST_SECTIONS.filter(
          (section): section is Extract<typeof section, { card: 'grid' }> =>
            section.card === 'grid',
        ).map((section) => {
          const Card = CARDS[section.key];
          return (
            <HubCard
              key={section.key}
              title={section.label}
              to={contestSectionPath(org, contest, section.key)}
            >
              <p>{section.line}</p>
              <Card path={{ org, contest }} />
            </HubCard>
          );
        })}
      </CardGrid>
    </Page>
  );
}
