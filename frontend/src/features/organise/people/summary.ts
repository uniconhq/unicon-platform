import { useQuery } from '@tanstack/react-query';
import { queryView, type QueryView } from '@/api/query';
import type { Invite } from '@/api/schema';
import { counted } from '@/lib/counted';
import { invitesQuery } from '../invites/invites';
import { usePeopleMay } from '../shared/may';
import type { RolePlace } from '../shared/roles';
import { useHolders } from './holders';

/**
 * What an organisers card says, such as "3 organisers, 2 invites pending".
 * Someone who does not observe the place is not shown the list, and the card
 * says whose it is.
 */
export function useOrganisersLine(place: RolePlace): QueryView<string> {
  const may = usePeopleMay(place);
  const observes = may?.see_people === true;
  const holders = queryView(useHolders(place, { enabled: observes }));
  const invites = queryView(
    useQuery<Invite[]>({ ...invitesQuery(place), enabled: observes }),
  );
  if (may === undefined) return { state: 'loading' };
  if (!observes) {
    return {
      state: 'ready',
      data: `Only the ${place.kind}'s organisers see this list.`,
    };
  }
  if (holders.state !== 'ready') return holders;
  const pending =
    invites.state === 'ready'
      ? invites.data.filter(
          (invite) =>
            invite.grants !== 'contestant' &&
            invite.status === 'pending' &&
            !invite.expired,
        ).length
      : 0;
  const people = counted(holders.data.length, 'organiser');
  return {
    state: 'ready',
    data: pending === 0 ? people : `${people}, ${counted(pending, 'invite')} pending`,
  };
}
