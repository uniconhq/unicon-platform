import { useState, type SubmitEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { FileDrop } from '@/ui/FileDrop';
import { Progress } from '@/ui/Progress';
import { Group } from '@/ui/layout';
import { formatSize } from '@/lib/size';
import type { TaskPlace } from '../../shared/place';
import { OpenUploads } from '../../shared/OpenUploads';
import {
  tokenListed,
  useTaskUpload,
  type UploadState,
} from '../../shared/use-task-upload';
import { useTaskSave } from '../use-task-save';
import { Refused, TaskSaveAnswer } from '../TaskSaveAnswer';
import shared from '../../shared/organise.module.css';
import classes from '../../shared/files.module.css';

/** An upload arrived for `path`, saved at `token`, the file's when it began. */
type ArrivedUpload = {
  upload: string;
  path: string;
  token: string | null;
  size: number;
};

const plannedOf = ({ upload, path, token, size }: ArrivedUpload) => ({
  planned: [{ upload, path, token, size }],
});

function UnderWay({ state }: { state: UploadState }) {
  if (state.stage === 'storing') return <BodyText>Finishing upload…</BodyText>;
  if (state.stage !== 'hashing' && state.stage !== 'sending') return null;
  const percent = Math.round(state.share * 100);
  return (
    <div className={shared.stack}>
      <BodyText tone="secondary">
        {state.stage === 'hashing'
          ? `Getting the file ready: ${String(percent)}%`
          : `Uploading: ${String(percent)}%`}
      </BodyText>
      <Progress value={percent} label={state.stage === 'hashing' ? 'Read' : 'Sent'} />
      <BodyText tone="secondary">
        Choose the same file after reloading to resume its missing parts.
      </BodyText>
    </div>
  );
}

/**
 * A file of a task that is an upload, replaced by uploading it again: the
 * new file is saved over the old one at once, presenting the token the old
 * one was read with. A save that needs an answer first (a confirmation in a
 * running contest, someone else's file at the path) holds the upload until
 * it is answered, and says plainly that leaving loses it.
 */
export function TaskUpload({
  place,
  again,
  onClose,
}: {
  place: TaskPlace;
  /** The file uploaded again: its path and the token it was read with. */
  again: { path: string; token: string };
  onClose: () => void;
}) {
  const upload = useTaskUpload(place);
  const [file, setFile] = useState<File | null>(null);
  const [held, setHeld] = useState<ArrivedUpload | null>(null);

  const { state } = upload;
  const working =
    state.stage === 'hashing' || state.stage === 'sending' || state.stage === 'storing';

  const saving = useTaskSave(place, () => {
    upload.reset();
    setHeld(null);
    setFile(null);
  });
  const busy = working || saving.busy;
  const unsaved = held !== null && !saving.busy;

  const choose = (chosen: File[]) => {
    setFile(chosen[0] ?? null);
    saving.drop();
    upload.reset();
    setHeld(null);
  };

  const start = async (event: SubmitEvent) => {
    event.preventDefault();
    if (file === null) return;
    saving.drop();
    setHeld(null);
    const arrived = await upload.start(file, again.path, again.token);
    if (arrived === null) return;
    const mine = { ...arrived, size: file.size };
    setHeld(mine);
    await saving.send(plannedOf(mine));
  };

  const discard = async () => {
    if (held !== null && !(await upload.cancel(held.upload))) return;
    saving.drop();
    upload.reset();
    setHeld(null);
  };

  return (
    <section className={classes.upload} aria-label={`Upload ${again.path} again`}>
      <form className={shared.stack} onSubmit={(event) => void start(event)}>
        <FileDrop
          label={`New ${again.path}`}
          description="A file of any size. It replaces the one there."
          files={file === null ? [] : [file]}
          onChange={choose}
          disabled={busy}
        />
        <Group gap="xs">
          <Button
            type="submit"
            loading={busy}
            disabled={file === null || held !== null}
          >
            Upload and save
          </Button>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            Close
          </Button>
        </Group>
      </form>

      <div role="status" aria-label="Uploading">
        <UnderWay state={state} />
        {saving.busy && (
          <BodyText tone="secondary">
            Saving {held?.path ?? 'the file'} into the task…
          </BodyText>
        )}
      </div>
      {state.stage === 'refused' && <Refused error={state.error} />}

      <TaskSaveAnswer saving={saving} onDiscard={saving.drop} />

      {unsaved && (
        <div className={shared.panel} role="alert">
          <BodyText>
            <span className={shared.mono}>{held.path}</span>
            {`, ${formatSize(held.size)},`} has been uploaded but is not saved into the
            task. It stays available under Unfinished uploads after reloading.
          </BodyText>
          <Group gap="xs">
            <Button variant="secondary" onClick={() => void discard()}>
              Discard it
            </Button>
          </Group>
        </div>
      )}
    </section>
  );
}

/** Recover an interrupted task file through the same save and confirmation flow. */
export function TaskResumeUploads({
  place,
  disabled,
}: {
  place: TaskPlace;
  disabled: boolean;
}) {
  const queryClient = useQueryClient();
  const upload = useTaskUpload(place);
  const saving = useTaskSave(place, () => upload.reset());
  const busy =
    disabled ||
    saving.busy ||
    ['hashing', 'sending', 'storing'].includes(upload.state.stage);
  return (
    <>
      <OpenUploads
        place={place}
        disabled={busy}
        onAborted={() => {
          saving.drop();
          upload.reset();
        }}
        onStored={async (row) => {
          const token = await tokenListed(queryClient, place, row.path);
          await saving.send(
            plannedOf({ upload: row.id, path: row.path, token, size: row.size }),
          );
        }}
        onChoose={async (row, file) => {
          const arrived = await upload.start(file, row.path, undefined, row.sha256);
          if (arrived !== null)
            await saving.send(plannedOf({ ...arrived, size: file.size }));
        }}
      />
      <UnderWay state={upload.state} />
      {upload.state.stage === 'refused' && <Refused error={upload.state.error} />}
      <TaskSaveAnswer saving={saving} onDiscard={saving.drop} />
    </>
  );
}
