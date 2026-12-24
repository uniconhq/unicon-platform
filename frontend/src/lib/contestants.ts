import type { MyEntry } from '@/api/schema';
import type { ContestantMember, ContestantStatus } from '@/api/types';

/** A contest says "team" only when a contestant may hold more than one person.
 * */
export function inTeams(sizes: Pick<MyEntry, 'most'>): boolean {
  return sizes.most > 1;
}

/** `adder` is who added them, as the reader knows them: "an organiser" to a contestant.
 * */
export function wayText(
  member: Pick<ContestantMember, 'way_kind' | 'way_name'>,
  adder: 'an organiser' | 'a manager',
): string {
  switch (member.way_kind) {
    case 'invite':
      return 'Invited';
    case 'signup':
      return member.way_name === null ? 'Signed up' : `Signed up: ${member.way_name}`;
    case 'organiser':
      return `Added by ${adder}`;
  }
}

export function sizeSentence({
  most,
  fewest,
}: Pick<MyEntry, 'most' | 'fewest'>): string {
  if (most <= 1) return 'Everyone enters alone.';
  if (fewest === most) return `A team has exactly ${String(most)} people.`;
  if (fewest <= 1)
    return `A team has up to ${String(most)} people, and one person may enter alone.`;
  return `A team has ${String(fewest)} to ${String(most)} people.`;
}

export function lockSentence(locks: MyEntry['locks'], locked: boolean): string {
  if (locked)
    return 'Your team is fixed now: only the organisers can change who is in it.';
  return locks === 'start'
    ? 'Until the contest starts, any member may invite others, rename the team or leave it. From the start, the team is fixed.'
    : 'Until your team first submits, any member may invite others, rename the team or leave it. From that submission, the team is fixed.';
}

export const STATUS_WORD: Record<ContestantStatus, string> = {
  pending: 'Waiting for approval',
  approved: 'Approved',
  rejected: 'Rejected',
  removed: 'Removed',
};

export function memberName(member: Pick<ContestantMember, 'user'>): string {
  return member.user?.username ?? 'Deleted account';
}
