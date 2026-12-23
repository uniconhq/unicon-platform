import type { ReactNode } from 'react';
import { $api, queryView } from '@/api/query';
import { BodyText } from '@/ui/BodyText';
import { CardGrid, HubCard } from '@/ui/HubCard';
import { Page, PageHeader } from '@/ui/Page';
import { PageLink } from '@/ui/PageLink';
import { Loaded } from '@/ui/feedback/Loaded';
import { useOrgParam } from '@/lib/route-params';
import { ORG_SECTIONS, orgSectionPath, type OrgSectionKey } from '@/lib/sections';
import { counted } from '@/lib/counted';
import { useOrganisersLine } from '../people/summary';
import { useOrgMay } from '../shared/may';
import { OrgContests } from './OrgContests';

const ORG = '/api/v1/orgs/{org}';

function shownName(org: string, displayName: string | null | undefined): string {
  return displayName !== null && displayName !== undefined && displayName !== ''
    ? displayName
    : org;
}

function OrganisersCard({ org }: { org: string }) {
  return (
    <Loaded view={useOrganisersLine({ kind: 'org', org })} compact>
      {(line) => <BodyText>{line}</BodyText>}
    </Loaded>
  );
}

function QuestionsCard({ org }: { org: string }) {
  const view = queryView(
    $api.useQuery('get', '/api/v1/orgs/{org}/questions', {
      params: { path: { org } },
    }),
  );
  return (
    <Loaded view={view} compact>
      {(open) => (
        <BodyText>
          {open.length === 0
            ? 'No questions are waiting for an answer.'
            : `${counted(open.length, 'question waits', 'questions wait')} for an answer.`}
        </BodyText>
      )}
    </Loaded>
  );
}

function SettingsCard({ org }: { org: string }) {
  const view = queryView($api.useQuery('get', ORG, { params: { path: { org } } }));
  return (
    <Loaded view={view} compact>
      {(profile) => (
        <BodyText>
          Shown as {shownName(org, profile.display_name)}
          {profile.description === '' ? ', with no description.' : '.'}
        </BodyText>
      )}
    </Loaded>
  );
}

function OrgMachinesCard() {
  return <BodyText>The computers that grade this org’s contests.</BodyText>;
}

const CARDS: Record<OrgSectionKey, (props: { org: string }) => ReactNode> = {
  organisers: OrganisersCard,
  questions: QuestionsCard,
  settings: SettingsCard,
  machines: OrgMachinesCard,
};

/** Nothing here changes anything: the forms are on the sections' pages. */
export function OrgPage() {
  const org = useOrgParam();
  const administers = useOrgMay(org).edit;
  const profile = $api.useQuery('get', ORG, { params: { path: { org } } }).data;

  return (
    <Page>
      <PageHeader
        title={shownName(org, profile?.display_name)}
        links={
          administers ? (
            <PageLink to={orgSectionPath(org, 'settings')} label="Edit the org">
              Edit
            </PageLink>
          ) : undefined
        }
      >
        {profile !== undefined && profile.description !== '' && (
          <BodyText size="md">{profile.description}</BodyText>
        )}
      </PageHeader>
      <OrgContests org={org} />
      <CardGrid label="The org's sections">
        {ORG_SECTIONS.map((section) => {
          const Card = CARDS[section.key];
          return (
            <HubCard
              key={section.key}
              title={section.label}
              to={orgSectionPath(org, section.key)}
            >
              <Card org={org} />
            </HubCard>
          );
        })}
      </CardGrid>
    </Page>
  );
}
