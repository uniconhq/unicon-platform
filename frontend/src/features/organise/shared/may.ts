import type { UseQueryResult } from '@tanstack/react-query';
import { isRefusal } from '@/api/problem';
import { $api } from '@/api/query';
import type { OrgMay, PlaceMay } from '@/api/schema';
import type { RolePlace } from './roles';

/** Before the server has said: nothing to do. */
const NOTHING_AT_ORG: OrgMay = {
  edit: false,
  create_contest: false,
  see_people: false,
  manage_people: false,
  give_admin: false,
  machines: false,
};
const NOTHING_AT_PLACE: PlaceMay = {
  manage: false,
  edit_admin_settings: false,
  locked_keys: [],
  see_people: false,
  manage_people: false,
  give_admin: false,
};

type Place = Exclude<RolePlace, { kind: 'org' }>;

/**
 * What the server last said, kept when it cannot be read again, so a form
 * keeps what is typed in it; `nothing` once the server refuses the read, or
 * when it never answered.
 */
function mayOf<May>(
  read: UseQueryResult<{ may: May }, unknown>,
  nothing: May,
): May | undefined {
  const refused = isRefusal(read.error);
  return refused || read.isLoadingError ? nothing : read.data?.may;
}

function useOrgRead(org: string, enabled: boolean): OrgMay | undefined {
  const read = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}',
    { params: { path: { org } } },
    { enabled },
  );
  return mayOf(read, NOTHING_AT_ORG);
}

/**
 * From the contest's own read, which tells it even while its settings do
 * not read, or a task's state.
 */
function usePlaceRead(place: Place, enabled: boolean): PlaceMay | undefined {
  const task = place.kind === 'task' ? place.task : '';
  const contest = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}',
    { params: { path: { org: place.org, contest: place.contest } } },
    { enabled: enabled && place.kind === 'contest' },
  );
  const state = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}',
    { params: { path: { org: place.org, contest: place.contest, task } } },
    { enabled: enabled && place.kind === 'task' },
  );
  const read = place.kind === 'task' ? state : contest;
  return mayOf(read, NOTHING_AT_PLACE);
}

export function useOrgMay(org: string): OrgMay {
  return useOrgRead(org, true) ?? NOTHING_AT_ORG;
}

export function usePlaceMay(place: Place): PlaceMay {
  return usePlaceRead(place, true) ?? NOTHING_AT_PLACE;
}

/** Undefined until the server has said, for a form to wait on. */
export function usePlaceMayRead(place: Place): PlaceMay | undefined {
  return usePlaceRead(place, true);
}

export type PeopleMay = Pick<OrgMay, 'see_people' | 'manage_people' | 'give_admin'>;

export function usePeopleMay(place: RolePlace): PeopleMay | undefined {
  const atOrg = useOrgRead(place.org, place.kind === 'org');
  const atPlace = usePlaceRead(
    place.kind === 'org' ? { kind: 'contest', org: place.org, contest: '' } : place,
    place.kind !== 'org',
  );
  return place.kind === 'org' ? atOrg : atPlace;
}
