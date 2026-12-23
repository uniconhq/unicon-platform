import { useState } from 'react';
import { $api } from '@/api/query';
import { toApiError } from '@/api/problem';
import { Button } from '@/ui/Button';
import { Modal } from '@/ui/Modal';
import { BodyText } from '@/ui/BodyText';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { SectionTitle } from '@/ui/SectionTitle';
import { Group, Stack } from '@/ui/layout';
import { loginHref, useEndSession } from '@/session';
import { soleAdminScopes } from './sole-admin';
import { ownedWorkflows } from './owned-workflows';
import classes from './DangerZone.module.css';

type Action = 'deactivate' | 'delete';

const EXPLANATION: Record<Action, string> = {
  deactivate:
    'Your account is switched off, so you cannot sign in until a platform admin turns it back on.',
  delete:
    'Your account is removed for good. Your results stay on the leaderboards as “Deleted user”, and the files you saved or submitted keep the name they were made under. This cannot be undone.',
};

const CONFIRM: Record<Action, string> = {
  deactivate: 'Deactivate account',
  delete: 'Delete account',
};

const QUESTION: Record<Action, string> = {
  deactivate: 'Deactivate your account?',
  delete: 'Delete your account?',
};

/**
 * Both are Forgejo operations underneath, so each states what it does and
 * whether it can be undone before it asks. A refusal is shown as it came: the
 * scopes where this person is the only admin, or the workflows they own,
 * which tasks may use. The backend demands a recent sign in; that answer arrives as
 * `fresh_sign_in_required` and turns the dialog into a second sign-in button
 * rather than an error.
 */
export function DangerZone() {
  const [action, setAction] = useState<Action | null>(null);
  const endSession = useEndSession();

  const finish = () => endSession();

  const deactivate = $api.useMutation('post', '/api/v1/me/deactivate', {
    onSuccess: finish,
  });
  const remove = $api.useMutation('delete', '/api/v1/me', { onSuccess: finish });

  const mutation = action === 'delete' ? remove : deactivate;
  const error = action === null ? null : mutation.error;
  const apiError = error === null ? null : toApiError(error);
  const scopes = apiError?.code === 'sole_admin' ? soleAdminScopes(apiError) : [];
  const workflows = apiError?.code === 'workflow_owner' ? ownedWorkflows(apiError) : [];

  const close = () => {
    setAction(null);
    deactivate.reset();
    remove.reset();
  };

  return (
    <Stack gap="sm">
      <SectionTitle>Deactivate or delete your account</SectionTitle>
      <BodyText size="md">
        A platform admin can turn a deactivated account back on. A deleted account is
        gone for good.
      </BodyText>
      <Group gap="sm" align="stretch">
        <Button variant="secondary" onClick={() => setAction('deactivate')}>
          Deactivate account
        </Button>
        <Button variant="danger" onClick={() => setAction('delete')}>
          Delete account
        </Button>
      </Group>

      {action !== null && (
        <Modal
          opened
          onClose={close}
          title={QUESTION[action]}
          dismissable={!mutation.isPending}
        >
          <Stack gap={14}>
            <BodyText size="md">{EXPLANATION[action]}</BodyText>

            {apiError !== null && (
              <div className={classes.problem}>
                <ErrorBlock
                  error={apiError}
                  compact
                  heading={
                    action === 'delete'
                      ? 'Couldn’t delete the account'
                      : 'Couldn’t deactivate the account'
                  }
                />
                {scopes.length > 0 && (
                  <ul className={classes.named}>
                    {scopes.map((scope) => (
                      <li key={`${scope.kind}:${scope.name}`}>
                        {scope.name} ({scope.kind})
                      </li>
                    ))}
                  </ul>
                )}
                {workflows.length > 0 && (
                  <ul className={classes.named}>
                    {workflows.map((workflow) => (
                      <li key={workflow}>{workflow}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <Group gap="sm" align="stretch">
              {apiError?.code === 'fresh_sign_in_required' ? (
                <Button href={loginHref('/account')}>Sign in again</Button>
              ) : (
                <Button
                  variant="danger"
                  loading={mutation.isPending}
                  onClick={() => mutation.mutate({})}
                >
                  {CONFIRM[action]}
                </Button>
              )}
              <Button variant="secondary" disabled={mutation.isPending} onClick={close}>
                Cancel
              </Button>
            </Group>
          </Stack>
        </Modal>
      )}
    </Stack>
  );
}
