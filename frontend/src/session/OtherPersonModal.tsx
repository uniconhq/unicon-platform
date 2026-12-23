import { reloadPage } from '@/lib/leave';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Modal } from '@/ui/Modal';
import classes from './SessionExpiredModal.module.css';

/** In place of a page whose person is no longer the one signed in. */
export function OtherPersonModal({ openedFor }: { openedFor: string }) {
  return (
    <Modal
      opened
      onClose={() => {}}
      title={`This page was opened for ${openedFor}`}
      dismissable={false}
    >
      <BodyText size="md">
        Someone else has signed in on another tab since. Anything {openedFor} had typed
        here and not sent is gone, and none of it was sent as them. Reload the page to
        carry on.
      </BodyText>
      <div className={classes.actions}>
        <Button onClick={reloadPage}>Reload the page</Button>
      </div>
    </Modal>
  );
}
