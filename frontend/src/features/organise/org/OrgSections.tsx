import { Card } from '@/ui/Card';
import { useOrgParam } from '@/lib/route-params';
import { ORG_SECTIONS, sectionOf } from '@/lib/sections';
import { PeopleSection } from '../people/PeopleSection';
import { useOrgMay } from '../may';
import { SectionPage } from '../SectionPage';
import { OrgProfile } from './OrgProfile';
import { OrgMachines } from './OrgMachines';

/** Everyone who organises the whole org, and the invites to join them. */
export function OrgOrganisersPage() {
  const org = useOrgParam();
  return (
    <SectionPage section={sectionOf(ORG_SECTIONS, 'organisers')}>
      <PeopleSection place={{ kind: 'org', org }} />
    </SectionPage>
  );
}

/** The org's display name and description, which its admin changes. */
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

/** The org's grading machines, which its admin adds and removes. */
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
