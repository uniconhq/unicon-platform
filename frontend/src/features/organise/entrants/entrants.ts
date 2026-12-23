import { $api } from '@/api/query';
import type { OrganisedEntrant } from '@/api/schema';
import { counted } from '@/lib/counted';

export const ENTRANTS = '/api/v1/orgs/{org}/contests/{contest}/organise/entrants';
export const ENTRANT = `${ENTRANTS}/{entrant_id}` as const;

export type Path = { org: string; contest: string };

/** Read again now and then, since nothing pushes a change of entrant. */
export function useEntrants(
  org: string,
  contest: string,
  { enabled = true, every }: { enabled?: boolean; every?: number } = {},
) {
  return $api.useQuery(
    'get',
    ENTRANTS,
    { params: { path: { org, contest } } },
    { enabled, refetchInterval: every },
  );
}

/** The asker key questions and leaderboard rows use: `entrant.` and the id's 32 hex digits. */
function askerOf(entrant: Pick<OrganisedEntrant, 'id'>): string {
  return `entrant.${entrant.id.replaceAll('-', '')}`;
}

/** "An entrant" until the list is read, or when the asker is not in it. */
export function useEntrantName(org: string, contest: string | null, asker: string) {
  const entrants = useEntrants(org, contest ?? '', { enabled: contest !== null }).data;
  return (
    entrants?.find((entrant) => askerOf(entrant) === asker)?.display_name ??
    'An entrant'
  );
}

/** Whether it holds a place, and so may be given extra time or another member. */
export function isRegistered({ status }: Pick<OrganisedEntrant, 'status'>): boolean {
  return status === 'pending' || status === 'approved';
}

export function entrantsLine(entrants: OrganisedEntrant[]): string {
  if (entrants.length === 0) return 'Nobody has registered yet.';
  const waiting = entrants.filter((one) => one.status === 'pending').length;
  const all = counted(entrants.length, 'entrant');
  return waiting === 0 ? `${all}.` : `${all}, ${String(waiting)} waiting for approval.`;
}

/** An extension in whole minutes, as the table shows it and the form starts from. */
export function minutesOf(seconds: number): number {
  return Math.round(seconds / 60);
}
