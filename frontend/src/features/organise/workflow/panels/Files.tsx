import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { TreeEntry } from '@/api/schema';
import type { SaveChange } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { FileDrop } from '@/ui/FileDrop';
import { Progress } from '@/ui/Progress';
import { TextInput } from '@/ui/TextInput';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Group } from '@/ui/layout';
import { lastPart } from '@/lib/last-part';
import { listed } from '@/lib/listed';
import { SavedEntry, SavedFolder } from '../../shared/FilePreview';
import { folderOf, treeQuery } from '../../shared/place';
import { OpenUploads } from '../../shared/OpenUploads';
import { tokenListed } from '../../shared/use-task-upload';
import { refsOf, type Workflow } from '../model';
import {
  staged,
  useStagedUpload,
  type StagedUpload,
  type Staging,
} from '../draft/staged-upload';
import { fileType } from '../words';
import classes from './panels.module.css';
import shared from '../workflow.module.css';

export function UploadProgress({
  state,
  error,
}: Pick<StagedUpload, 'state' | 'error'>) {
  return (
    <>
      {(state.stage === 'hashing' || state.stage === 'sending') && (
        <Progress
          value={Math.round(state.share * 100)}
          label={state.stage === 'hashing' ? 'Getting the file ready' : 'Uploading'}
        />
      )}
      {state.stage === 'storing' && <BodyText>Finishing upload…</BodyText>}
      {error !== null && <ErrorBlock error={error} compact heading="Couldn’t upload" />}
    </>
  );
}

function Waiting({
  changes,
  locked,
  onChange,
}: {
  changes: SaveChange[];
  locked: boolean;
  onChange: Staging['onChange'];
}) {
  if (changes.length === 0) return null;
  return (
    <ul aria-label="File changes">
      {changes.map((change) => (
        <li key={change.path}>
          <BodyText>
            {change.path}:{' '}
            {change.remove ? 'removed on Save' : 'uploaded, waiting for Save'}
          </BodyText>
          <Button
            size="xs"
            variant="secondary"
            disabled={locked}
            onClick={() =>
              onChange((current) =>
                current.filter((entry) => entry.path !== change.path),
              )
            }
          >
            Undo {change.path}
          </Button>
        </li>
      ))}
    </ul>
  );
}

function stepsReading(workflow: Workflow, path: string): string[] {
  return workflow.steps
    .filter((step) =>
      Object.values(step.with).some((value) =>
        refsOf(value).some(
          (ref) =>
            ref.kind === 'workflow' &&
            (ref.name === path ||
              (ref.name.endsWith('/') && path.startsWith(ref.name))),
        ),
      ),
    )
    .map((step) => step.id);
}

/**
 * The drawer of every file of the workflow, opened from the bar. Replace and
 * Remove are not offered for a file Unicon writes. Removing a file a step reads
 * asks first, naming the steps, as they would read nothing.
 */
export function WorkflowFiles({
  workflow,
  ...staging
}: Staging & { workflow: Workflow }) {
  const { place, changes, onChange, disabled } = staging;
  const queryClient = useQueryClient();
  const [folder, setFolder] = useState('');
  const [selected, setSelected] = useState<TreeEntry | null>(null);
  const [asking, setAsking] = useState(false);
  const { upload: send, state, error, busy } = useStagedUpload(staging);
  const locked = disabled || busy;
  const readers = selected === null ? [] : stepsReading(workflow, selected.path);

  const upload = (files: File[], replacing?: TreeEntry) =>
    void send(
      files,
      (file) =>
        replacing?.path ??
        [folder.trim().replace(/^\/+|\/+$/g, ''), file.webkitRelativePath || file.name]
          .filter(Boolean)
          .join('/'),
      replacing,
    );

  const remove = (entry: TreeEntry) => {
    setAsking(false);
    onChange((current) => [
      ...current.filter((change) => change.path !== entry.path),
      { path: entry.path, token: entry.token, encoding: 'utf-8', remove: true },
    ]);
  };

  return (
    <section className={classes.panel} aria-label="Files">
      <OpenUploads
        place={place}
        disabled={locked}
        onAborted={(id) =>
          onChange((current) => current.filter((change) => change.upload !== id))
        }
        onStored={async (row) => {
          staging.onBusy(true);
          try {
            const token = await tokenListed(queryClient, place, row.path);
            onChange((current) =>
              staged(current, {
                path: row.path,
                token,
                upload: row.id,
                encoding: 'utf-8',
                remove: false,
              }),
            );
          } finally {
            staging.onBusy(false);
          }
        }}
        onChoose={(row, file) => send([file], () => row.path, undefined, row.sha256)}
      />
      <BodyText size="sm" tone="secondary">
        Programs and other files the steps read as workflow.&lt;path&gt;. Changes wait
        for Save, and a published version keeps the files as they were. Anyone signed in
        can read a published version’s files. Keep hidden answers and other secret files
        in the task.
      </BodyText>
      <SavedFolder
        place={place}
        path=""
        title="Saved files"
        heading="Saved files"
        onChoose={(entry) => {
          setAsking(false);
          setSelected(entry);
        }}
      />
      {selected !== null && !selected.unicon && (
        <div className={shared.stack}>
          <FileDrop
            label={`Replace ${selected.path}`}
            files={[]}
            onChange={(files) => upload(files.slice(0, 1), selected)}
            disabled={locked}
          />
          {asking ? (
            <div role="alert" className={shared.stack}>
              <BodyText size="sm">
                {listed(readers)} {readers.length === 1 ? 'reads' : 'read'}{' '}
                {selected.path}, and would read nothing once it is removed.
              </BodyText>
              <Group gap={8} align="stretch">
                <Button
                  size="xs"
                  variant="danger"
                  disabled={locked}
                  onClick={() => remove(selected)}
                >
                  Remove it anyway
                </Button>
                <Button size="xs" variant="secondary" onClick={() => setAsking(false)}>
                  Keep it
                </Button>
              </Group>
            </div>
          ) : (
            <div>
              <Button
                size="xs"
                variant="danger"
                disabled={locked || selected.token === null}
                onClick={() => {
                  if (readers.length > 0) setAsking(true);
                  else remove(selected);
                }}
              >
                Remove {selected.path}
              </Button>
            </div>
          )}
        </div>
      )}
      <Waiting changes={changes} locked={locked} onChange={onChange} />
      <div className={classes.addFiles}>
        <FileDrop
          label="Add files"
          description="Each uploads as it is dropped."
          files={[]}
          onChange={(files) => upload(files)}
          folder
          disabled={locked}
        />
        <TextInput
          label="Into folder (optional)"
          description="Such as scorer. Empty puts them at the top."
          value={folder}
          onChange={setFolder}
          disabled={locked}
        />
      </div>
      <UploadProgress state={state} error={error} />
    </section>
  );
}

/**
 * A file a step reads is not removed here, as the step would read nothing;
 * Files on the toolbar removes it.
 */
export function BoxFiles({ path, staging }: { path: string; staging: Staging }) {
  const { place, changes, onChange, disabled } = staging;
  const { upload, state, error, busy } = useStagedUpload(staging);
  const locked = disabled || busy;
  const folder = fileType(path) === 'folder';
  const at = path.replace(/\/$/, '');
  const listing = useQuery(treeQuery(place, folderOf(at)));
  const saved = listing.data?.find((entry) => entry.path === at) ?? null;
  const waiting = changes.filter((change) =>
    folder ? change.path.startsWith(`${at}/`) : change.path === at,
  );
  const name = lastPart(at);

  return (
    <div className={shared.stack}>
      {saved !== null && <SavedEntry place={place} entry={saved} />}
      {folder ? (
        <FileDrop
          label={`Add files to ${name}`}
          description="Each uploads as it is dropped."
          files={[]}
          folder
          disabled={locked}
          onChange={(files) =>
            void upload(
              files,
              (file) => `${at}/${file.webkitRelativePath || file.name}`,
            )
          }
        />
      ) : (
        <FileDrop
          label={saved === null ? `Upload ${name}` : `Replace ${name}`}
          files={[]}
          disabled={locked}
          onChange={(files) =>
            void upload(files.slice(0, 1), () => at, saved ?? undefined)
          }
        />
      )}
      <UploadProgress state={state} error={error} />
      <Waiting changes={waiting} locked={locked} onChange={onChange} />
    </div>
  );
}
