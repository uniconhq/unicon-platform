import { $api } from '@/api/query';
import type { OrganisedContestant } from '@/api/schema';
import { counted } from '@/lib/counted';

export const CONTESTANTS = '/api/v1/orgs/{org}/contests/{contest}/organise/contestants';
export const CONTESTANT = `${CONTESTANTS}/{contestant_id}` as const;

export type Path = { org: string; contest: string };

/** Read again now and then, since nothing pushes a change of contestant. */
export function useContestants(
  org: string,
  contest: string,
  { enabled = true, every }: { enabled?: boolean; every?: number } = {},
) {
  return $api.useQuery(
    'get',
    CONTESTANTS,
    { params: { path: { org, contest } } },
    { enabled, refetchInterval: every },
  );
}

/** The asker key questions and leaderboard rows use: `contestant` and the id's 32 hex
 * digits. */
function askerOf(contestant: Pick<OrganisedContestant, 'id'>): string {
  return `contestant${contestant.id.replaceAll('-', '')}`;
}

/** "A contestant" until the list is read, or when the asker is not in it. */
export function useContestantName(org: string, contest: string | null, asker: string) {
  const contestants = useContestants(org, contest ?? '', {
    enabled: contest !== null,
  }).data;
  return (
    contestants?.find((contestant) => askerOf(contestant) === asker)?.display_name ??
    'A contestant'
  );
}

/** Whether it holds a place, and so may be given extra time or another member. */
export function isRegistered({ status }: Pick<OrganisedContestant, 'status'>): boolean {
  return status === 'pending' || status === 'approved';
}

export function contestantsLine(contestants: OrganisedContestant[]): string {
  if (contestants.length === 0) return 'Nobody has registered yet.';
  const waiting = contestants.filter((one) => one.status === 'pending').length;
  const all = counted(contestants.length, 'contestant');
  return waiting === 0 ? `${all}.` : `${all}, ${String(waiting)} waiting for approval.`;
}

/** An extension in whole minutes, as the table shows it and the form starts from. */
export function minutesOf(seconds: number): number {
  return Math.round(seconds / 60);
}
