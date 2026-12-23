import { Group, Stack } from '@mantine/core';
import { useEffect, useId } from 'react';
import { useBlocker } from 'react-router';
import { setUnsaved, unsavedForms, useUnsavedForms } from '@/lib/unsaved';
import { BodyText } from './BodyText';
import { Button } from './Button';
import { Modal } from './Modal';

/**
 * Leaving the page with changes not saved asks first: by a link, the
 * switcher or the browser's back, and by closing the tab. Another search on
 * the same page, such as a link that opens one of its fields, stays on it,
 * unless `search` says the search picks what the page shows, as a workflow's
 * version does. `id` is for a page that asks `useUnsavedForms` about this form.
 */
export function LeaveGuard({
  id,
  dirty,
  what = 'Your changes',
  search = false,
}: {
  id?: string;
  dirty: boolean;
  what?: string;
  search?: boolean;
}) {
  const ownId = useId();
  const form = id ?? ownId;
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    setUnsaved(form, { what, search });
    window.addEventListener('beforeunload', warn);
    return () => {
      setUnsaved(form, null);
      window.removeEventListener('beforeunload', warn);
    };
  }, [form, dirty, what, search]);
  return null;
}

/** Asks for every form at once, as the router takes one blocker: drawn once, around the pages. */
export function LeaveQuestion() {
  const blocker = useBlocker(
    ({ currentLocation: from, nextLocation: to }) =>
      unsavedForms().size > 0 &&
      (from.pathname !== to.pathname ||
        (from.search !== to.search &&
          [...unsavedForms().values()].some(({ search }) => search))),
  );
  // What was being saved as they left is saved, so nothing is left to ask about.
  const saved = useUnsavedForms().size === 0;
  useEffect(() => {
    if (saved && blocker.state === 'blocked') blocker.proceed();
  }, [saved, blocker]);
  return (
    <LeaveDialog
      opened={blocker.state === 'blocked'}
      onStay={() => blocker.reset?.()}
      onLeave={() => blocker.proceed?.()}
    />
  );
}

/** Names what every open form would lose. */
export function LeaveDialog({
  opened,
  onStay,
  onLeave,
}: {
  opened: boolean;
  onStay: () => void;
  onLeave: () => void;
}) {
  const lost = new Set([...unsavedForms().values()].map(({ what }) => what));
  return (
    <Modal opened={opened} onClose={onStay} title="Leave without saving?">
      <Stack gap={6}>
        {[...lost].map((what) => (
          <BodyText key={what} size="md">
            {what} are not saved. Leaving loses them.
          </BodyText>
        ))}
        <Group gap={8} align="stretch">
          <Button onClick={onStay}>Stay</Button>
          <Button variant="danger" onClick={onLeave}>
            Leave without saving
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
