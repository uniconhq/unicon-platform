import { useLocation } from 'react-router';
import { Card } from '@/ui/Card';
import { PageLink } from '@/ui/PageLink';
import { useContestParams } from '@/lib/route-params';
import { CONTEST_SECTIONS, orgSectionPath, sectionOf } from '@/lib/sections';
import { StoredSettings } from './settings/StoredSettings';
import { ContestSettings } from './settings/ContestSettings';
import { PeopleSection } from '../people/PeopleSection';
import { STORED, viewFilePath } from '../shared/contest-places';
import { usePlaceMay } from '../shared/may';
import { SectionPage } from '../shared/SectionPage';
import { AnnouncementsSection } from '../threads/AnnouncementsSection';
import { ContestQuestions } from '../threads/Questions';

/**
 * Read as the page opens, so the version it saves against is the one the
 * organiser started from. A manager sees the admin's settings and cannot
 * change them.
 */
export function ContestSettingsPage() {
  const { org, contest } = useContestParams();
  const may = usePlaceMay({ kind: 'contest', org, contest });
  // Closed unless a link leads to it, such as one to fix the settings.
  const { hash } = useLocation();
  return (
    <SectionPage
      place={{ kind: 'contest', org, contest }}
      allowed={may.edit_admin_settings}
      section={sectionOf(CONTEST_SECTIONS, 'settings')}
      links={<PageLink to={viewFilePath(org, contest)}>View file</PageLink>}
    >
      <Card>
        <ContestSettings org={org} contest={contest} />
      </Card>
      <section aria-label="The settings as stored" id={STORED}>
        <details open={hash === `#${STORED}`}>
          <summary>The settings as stored</summary>
          <Card>
            <StoredSettings place={{ kind: 'contest', org, contest }} />
          </Card>
        </details>
      </section>
    </SectionPage>
  );
}

export function ContestAnnouncementsPage() {
  const { org, contest } = useContestParams();
  return (
    <SectionPage section={sectionOf(CONTEST_SECTIONS, 'announcements')}>
      <AnnouncementsSection place={{ kind: 'contest', org, contest }} />
    </SectionPage>
  );
}

export function ContestQuestionsPage() {
  const { org, contest } = useContestParams();
  return (
    <SectionPage
      section={sectionOf(CONTEST_SECTIONS, 'questions')}
      links={
        <PageLink to={orgSectionPath(org, 'questions')}>
          Open questions across the org
        </PageLink>
      }
    >
      <Card>
        <ContestQuestions org={org} contest={contest} />
      </Card>
    </SectionPage>
  );
}

export function ContestOrganisersPage() {
  const { org, contest } = useContestParams();
  return (
    <SectionPage section={sectionOf(CONTEST_SECTIONS, 'organisers')}>
      <PeopleSection place={{ kind: 'contest', org, contest }} />
    </SectionPage>
  );
}
