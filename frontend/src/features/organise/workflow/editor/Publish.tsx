import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { $api } from '@/api/query';
import { toApiError, type ApiError } from '@/api/problem';
import type { DefinitionProblem, WorkflowDraft, WorkflowItem } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Modal } from '@/ui/Modal';
import { Group } from '@/ui/layout';
import { readWorkflow, type Workflow } from '../model';
import { placed, refusedProblems, type Placed } from '../draft/pins';
import type { Check } from '../draft/check';
import { ProblemList } from './Problems';
import type { Draft } from '../draft/use-workflow-draft';
import { nextVersion } from '../versions';
import classes from '../workflow.module.css';

type Refused = {
  error: ApiError;
  problems: DefinitionProblem[];
  /** The version asked for, when someone else made it first. */
  taken: string | null;
};

/** What stands between the draft as it is and its version `next`. */
function Before({
  next,
  unsaved,
  uploading,
  checking,
  problems,
}: {
  next: string;
  unsaved: boolean;
  uploading: boolean;
  checking: boolean;
  problems: number;
}) {
  return (
    <>
      {unsaved && (
        <BodyText size="md">
          {uploading
            ? `You have changes that are not saved, and a file is still uploading. Wait for it to end to save and publish ${next}.`
            : `You have changes that are not saved. Save and publish saves them, then publishes ${next}.`}
        </BodyText>
      )}
      {checking ? (
        <BodyText size="md">
          The draft is still being checked. Wait a moment for its answer.
        </BodyText>
      ) : problems === 1 ? (
        <BodyText size="md">
          One problem stops it: fix it first, from the list above the graph.
        </BodyText>
      ) : (
        problems > 1 && (
          <BodyText size="md">
            {problems} problems stop it: fix them first, from the list above the graph.
          </BodyText>
        )
      )}
    </>
  );
}

/** Why the version asked for was not made, and where to fix each problem. */
function NoVersion({
  refused: { error, problems, taken },
  versions,
  next,
  sent,
  onOpen,
  onReload,
}: {
  refused: Refused;
  versions: string[];
  next: string;
  sent: Workflow;
  onOpen: (placed: Placed) => void;
  onReload: () => void;
}) {
  const made = taken !== null && versions.includes(taken);
  return (
    <div role="alert" className={classes.stack}>
      <BodyText size="md">
        {made
          ? `Someone else published ${taken} meanwhile, so this will be ${next}.`
          : `No version was made: ${error.detail ?? error.message}`}
      </BodyText>
      <ProblemList placed={placed(problems, sent)} onOpen={onOpen} />
      {error.code === 'conflict' && !made && (
        <div>
          <Button variant="secondary" onClick={onReload}>
            Reload
          </Button>
        </div>
      )}
    </div>
  );
}

/**
 * The saved draft frozen as the next version, `v` and the number after the
 * highest. Unsaved changes are not in a version, so with changes it offers
 * "Save and publish", which saves them and publishes what was
 * saved; a save that fails or meets someone else's stops it.
 */
export function PublishVersion({
  page,
  draft,
  check: { checking, problems },
  open,
  onToggle,
  onOpen,
  onReload,
}: {
  page: WorkflowItem;
  draft: Draft;
  check: Pick<Check, 'checking' | 'problems'>;
  open: boolean;
  onToggle: (open: boolean) => void;
  /** Opens what a problem is at, in the workflow it was found in. */
  onOpen: (placed: Placed, sent: Workflow) => void;
  onReload: () => void;
}) {
  const { owner, name, versions } = page;
  const { dirty } = draft;
  const held = checking || problems.length > 0;
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [unsaved, setUnsaved] = useState<string | null>(null);
  const [refused, setRefused] = useState<Refused | null>(null);
  const make = $api.useMutation('post', '/api/v1/workflows/{owner}/{name}/versions');
  const next = nextVersion(versions);

  const pageKey = $api.queryOptions('get', '/api/v1/workflows/{owner}/{name}', {
    params: { path: { owner, name } },
  }).queryKey;

  const publish = async (saved: WorkflowDraft) => {
    setRefused(null);
    const asked = next;
    try {
      const made = await make.mutateAsync({
        params: { path: { owner, name } },
        body: {
          version: asked,
          token: saved.token,
          ...(saved.revision ? { revision: saved.revision } : {}),
        },
      });
      await queryClient.invalidateQueries({ queryKey: pageKey });
      await draft.onPublished(made.version, saved);
      onToggle(false);
    } catch (caught) {
      const error = toApiError(caught);
      // What was refused may be out of date (a version made, the draft saved
      // by someone else): read the workflow again, so the dialog offers what
      // holds now.
      await queryClient.invalidateQueries({ queryKey: pageKey });
      setRefused({
        error,
        problems: refusedProblems(error),
        taken: error.code === 'conflict' ? asked : null,
      });
    }
  };

  const saveAndPublish = async () => {
    setRefused(null);
    setUnsaved(null);
    const saved = await draft.write();
    if (saved.stage === 'saved') await publish(saved.result);
    else if ('error' in saved) setUnsaved(saved.error.detail ?? saved.error.message);
  };

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    await work();
    setBusy(false);
  };

  // What a version is made of.
  const sent = readWorkflow(draft.saved.request);
  return (
    <>
      <Button
        variant="secondary"
        onClick={() => {
          setRefused(null);
          setUnsaved(null);
          onToggle(true);
        }}
      >
        Publish version
      </Button>
      <Modal
        opened={open}
        onClose={() => onToggle(false)}
        title={`Publish ${next}`}
        dismissable={!busy}
      >
        <div className={classes.stack}>
          <BodyText size="md">
            {next} will hold the draft as it was last saved, and never change. Tasks
            choose a version to grade with, so it grades nothing until a task chooses
            it. Anyone signed in can read its files, so keep hidden answers and other
            secret files in the task.
          </BodyText>
          <Before
            next={next}
            unsaved={dirty}
            uploading={draft.uploading}
            checking={checking}
            problems={problems.length}
          />
          {unsaved !== null && (
            <div role="alert">
              <BodyText size="md">
                The draft was not saved, so nothing was published. {unsaved}
              </BodyText>
            </div>
          )}
          {refused !== null && (
            <NoVersion
              refused={refused}
              versions={versions}
              next={next}
              sent={sent}
              onOpen={(item) => {
                onToggle(false);
                onOpen(item, sent);
              }}
              onReload={() => {
                onToggle(false);
                onReload();
              }}
            />
          )}
          <Group gap={8} align="stretch">
            {dirty ? (
              <Button
                loading={busy}
                disabled={draft.uploading || draft.save.busy || held}
                onClick={() => void run(saveAndPublish)}
              >
                Save and publish {next}
              </Button>
            ) : (
              <Button
                loading={busy}
                disabled={held}
                onClick={() => void run(() => publish(draft.saved))}
              >
                Publish {next}
              </Button>
            )}
            <Button variant="secondary" disabled={busy} onClick={() => onToggle(false)}>
              Cancel
            </Button>
          </Group>
        </div>
      </Modal>
    </>
  );
}
