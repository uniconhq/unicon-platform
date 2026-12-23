import { LeaveGuard } from '@/ui/LeaveGuard';

/** Asks before leaving the draft with changes not saved, or with one still being typed. */
export function DraftGuard({ dirty }: { dirty: boolean }) {
  return <LeaveGuard dirty={dirty} what="Your changes to the draft" search />;
}
