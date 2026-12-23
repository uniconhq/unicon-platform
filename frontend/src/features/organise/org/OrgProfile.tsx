import { useEffect, useRef, useState, type SubmitEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toApiError } from '@/api/problem';
import { $api, queryView } from '@/api/query';
import type { OrgProfile as Profile } from '@/api/schema';
import { Button } from '@/ui/Button';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { SectionTitle } from '@/ui/SectionTitle';
import { TextInput } from '@/ui/TextInput';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { useFocusOnShow } from '@/lib/use-focus-on-show';
import { ChangedMeanwhile, SAVE_OVER } from '../shared/ChangedMeanwhile';
import { useOrgMay } from '../shared/may';
import { nowOf } from '../shared/refusals';
import classes from '../shared/organise.module.css';
import { DESCRIPTION_MAX } from './new-org';
import own from './org.module.css';

const ORG = '/api/v1/orgs/{org}';

const CHANGED = 'org_changed';

/**
 * The display name is sent as typed, so emptying it takes the org's own away
 * and Forgejo shows the org's name.
 */
function EditForm({
  org,
  profile,
  onDone,
}: {
  org: string;
  profile: Profile;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const readAgain = () =>
    queryClient.invalidateQueries({
      queryKey: $api.queryOptions('get', ORG, { params: { path: { org } } }).queryKey,
    });
  /** As the edit began, or as last shown since: not what the page has read meanwhile. */
  const [seen, setSeen] = useState<Profile>({
    display_name: profile.display_name,
    description: profile.description,
  });
  const update = $api.useMutation('patch', ORG, {
    onSuccess: readAgain,
    onError: (error) => {
      const found = nowOf<Profile>(error, CHANGED);
      if (found === null) return undefined;
      setSeen(found);
      return readAgain();
    },
  });
  const now = nowOf<Profile>(update.error, CHANGED);
  const [displayName, setDisplayName] = useState(profile.display_name ?? '');
  const [description, setDescription] = useState(profile.description);
  const first = useFocusOnShow<HTMLInputElement>();

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    try {
      await update.mutateAsync({
        params: { path: { org } },
        body: {
          display_name: displayName.trim(),
          description: description.trim(),
          seen,
        },
      });
      onDone();
    } catch {
      // The refusal shows beside the form, which keeps what was typed.
    }
  };

  return (
    <form
      className={classes.form}
      onSubmit={(event) => void submit(event)}
      aria-label="Edit the org"
    >
      <TextInput
        ref={first}
        label="Display name"
        placeholder={org}
        description="Left empty, the org’s name is shown."
        info="What people see in place of the org's name."
        value={displayName}
        onChange={setDisplayName}
        readOnly={update.isPending}
      />
      <TextInput
        label="Description"
        description={`At most ${String(DESCRIPTION_MAX)} characters.`}
        value={description}
        onChange={setDescription}
        readOnly={update.isPending}
      />
      {now !== null ? (
        <ChangedMeanwhile
          error={toApiError(update.error)}
          now={[
            { label: 'Display name now', value: now.display_name ?? '' },
            { label: 'Description now', value: now.description },
          ]}
        />
      ) : (
        update.error !== null && (
          <div className={classes.panel} role="alert">
            <ErrorBlock error={update.error} compact heading="Couldn’t save" />
          </div>
        )
      )}
      <Group gap="xs">
        <Button type="submit" loading={update.isPending}>
          {now === null ? 'Save' : SAVE_OVER}
        </Button>
        <Button variant="secondary" onClick={onDone} disabled={update.isPending}>
          Cancel
        </Button>
      </Group>
      <LeaveGuard
        dirty={
          displayName !== (seen.display_name ?? '') || description !== seen.description
        }
        what="Your changes to the name and description"
      />
    </form>
  );
}

/**
 * The org's display name and description as Forgejo holds them. An admin
 * of the org edits both in place; Forgejo lets only an owner change them,
 * so the backend writes them as the platform once it has checked the admin
 * role.
 */
export function OrgProfile({ org }: { org: string }) {
  const administers = useOrgMay(org).edit;
  const view = queryView($api.useQuery('get', ORG, { params: { path: { org } } }));
  const [editing, setEditing] = useState(false);
  const opener = useRef<HTMLDivElement>(null);
  const moveFocus = useRef(false);

  useEffect(() => {
    if (!moveFocus.current) return;
    moveFocus.current = false;
    opener.current?.querySelector('button')?.focus();
  }, [editing]);

  const close = () => {
    moveFocus.current = true;
    setEditing(false);
  };

  return (
    <div className={classes.stack}>
      <SectionTitle>Name and description</SectionTitle>
      <Loaded view={view} rows={2}>
        {(profile) =>
          editing ? (
            <EditForm org={org} profile={profile} onDone={close} />
          ) : (
            <>
              <dl className={own.fields} aria-label="About the org">
                <div>
                  <dt>Display name</dt>
                  <dd>
                    {profile.display_name !== null && profile.display_name !== ''
                      ? profile.display_name
                      : 'Not set, so the org’s name is shown.'}
                  </dd>
                </div>
                <div>
                  <dt>Description</dt>
                  <dd>
                    {profile.description !== '' ? profile.description : 'Not set.'}
                  </dd>
                </div>
              </dl>
              {administers && (
                <Group ref={opener} gap="xs">
                  <Button variant="secondary" onClick={() => setEditing(true)}>
                    Edit
                  </Button>
                </Group>
              )}
            </>
          )
        }
      </Loaded>
    </div>
  );
}
