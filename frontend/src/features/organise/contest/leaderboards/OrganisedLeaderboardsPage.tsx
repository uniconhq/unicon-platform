import { useContestParams } from '@/lib/route-params';
import { CONTEST_SECTIONS, sectionOf } from '@/lib/sections';
import { ContestForm } from '../../shared/ContestForm';
import { usePlaceMay } from '../../shared/may';
import { SectionPage } from '../../shared/SectionPage';
import { LeaderboardsForm } from './LeaderboardsForm';

export function OrganisedLeaderboardsPage() {
  const { org, contest } = useContestParams();
  const may = usePlaceMay({ kind: 'contest', org, contest });
  return (
    <SectionPage
      place={{ kind: 'contest', org, contest }}
      allowed={may.manage}
      section={sectionOf(CONTEST_SECTIONS, 'leaderboards')}
    >
      <ContestForm org={org} contest={contest}>
        {(props) => <LeaderboardsForm org={org} contest={contest} {...props} />}
      </ContestForm>
    </SectionPage>
  );
}
