import { useState } from 'react';
import { useNavigate } from 'react-router';
import { $api } from '@/api/query';
import { toApiError, type ApiError } from '@/api/problem';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Modal } from '@/ui/Modal';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Group } from '@/ui/layout';
import { useMe } from '@/session';
import { workflowPath } from '@/lib/organiser-paths';
import { OwnerAndName } from './OwnerAndName';
import classes from './workflow.module.css';

function NewWorkflowForm({
  sending,
  onCreate,
  onCancel,
}: {
  sending: boolean;
  onCreate: (owner: string, name: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [owner, setOwner] = useState(useMe().workflow_owners[0] ?? '');
  const [name, setName] = useState('');
  const [error, setError] = useState<ApiError | null>(null);
  return (
    <form
      className={classes.stack}
      aria-label="New workflow"
      onSubmit={(event) => {
        event.preventDefault();
        setError(null);
        onCreate(owner, name.trim()).catch((caught: unknown) =>
          setError(toApiError(caught)),
        );
      }}
    >
      <OwnerAndName
        owner={owner}
        name={name}
        setOwner={setOwner}
        setName={setName}
        sending={sending}
      />
      <BodyText size="sm" tone="secondary">
        It starts empty. Add its steps from the tray: primitives, or other workflows to
        nest.
      </BodyText>
      {error !== null && <ErrorBlock error={error} compact heading="Couldn’t create" />}
      <Group gap={8} align="stretch">
        <Button type="submit" loading={sending} disabled={name.trim() === ''}>
          Create workflow
        </Button>
        <Button variant="secondary" disabled={sending} onClick={onCancel}>
          Cancel
        </Button>
      </Group>
    </form>
  );
}

/** Make an empty draft under oneself or an org one manages. */
export function NewWorkflowButton() {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const create = $api.useMutation('post', '/api/v1/workflows');
  return (
    <>
      <Button onClick={() => setOpen(true)}>New workflow</Button>
      <Modal
        opened={open}
        onClose={() => setOpen(false)}
        title="New workflow"
        dismissable={!create.isPending}
      >
        {open && (
          <NewWorkflowForm
            sending={create.isPending}
            onCreate={async (owner, name) => {
              const made = await create.mutateAsync({ body: { owner, name } });
              await navigate(workflowPath(made.owner, made.name));
            }}
            onCancel={() => setOpen(false)}
          />
        )}
      </Modal>
    </>
  );
}
