import { Card } from '@/ui/Card';
import { useOrgParam } from '@/lib/route-params';
import { ORG_SECTIONS, sectionOf } from '@/lib/sections';
import { PeopleSection } from '../people/PeopleSection';
import { useOrgMay } from '../shared/may';
import { SectionPage } from '../shared/SectionPage';
import { OrgProfile } from './OrgProfile';
import { OrgMachines } from './OrgMachines';

export function OrgOrganisersPage() {
  const org = useOrgParam();
  return (
    <SectionPage section={sectionOf(ORG_SECTIONS, 'organisers')}>
      <PeopleSection place={{ kind: 'org', org }} />
    </SectionPage>
  );
}

export function OrgSettingsPage() {
  const org = useOrgParam();
  const may = useOrgMay(org);
  return (
    <SectionPage
      place={{ kind: 'org', org }}
      allowed={may.edit}
      section={sectionOf(ORG_SECTIONS, 'settings')}
    >
      <Card>
        <OrgProfile org={org} />
      </Card>
    </SectionPage>
  );
}

export function OrgMachinesPage() {
  const org = useOrgParam();
  const may = useOrgMay(org);
  return (
    <SectionPage
      place={{ kind: 'org', org }}
      allowed={may.machines}
      section={sectionOf(ORG_SECTIONS, 'machines')}
    >
      {may.machines && <OrgMachines org={org} />}
    </SectionPage>
  );
}
