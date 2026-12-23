import { Line } from '../shared/Line';
import type { RolePlace } from '../shared/roles';
import { useOrganisersLine } from './summary';

export function OrganisersLine({ place }: { place: RolePlace }) {
  return <Line view={useOrganisersLine(place)} say={(line) => line} />;
}
