import { useEffect, useRef, useState } from 'react';
import { BodyText } from '@/ui/BodyText';
import { FileDrop } from '@/ui/FileDrop';
import { Select } from '@/ui/Select';
import { UploadProgress } from './Files';
import { useStagedUpload, type Staging } from '../draft/staged-upload';
import { type Ref } from '../model';
import { fileType } from '../words';
import classes from './panels.module.css';
import shared from '../workflow.module.css';

/**
 * The file of the workflow an input becomes: one already among its files, or
 * a file uploaded here, which waits for Save as the Files drawer's do.
 */
export function GiveFromWorkflow({
  id,
  type,
  files,
  staging,
  onFile,
}: {
  id: string;
  type: 'file' | 'folder';
  files: Ref[];
  staging: Staging;
  onFile: (path: string) => void;
}) {
  const { upload, state, error, busy } = useStagedUpload(staging);
  const [taken, setTaken] = useState<string | null>(null);
  // An upload ends later: it becomes the file of the draft as it is then,
  // and of nothing once this choice is gone, its file staged all the same.
  const latest = useRef<((path: string) => void) | null>(onFile);
  useEffect(() => {
    latest.current = onFile;
  });
  useEffect(
    () => () => {
      latest.current = null;
    },
    [],
  );
  const locked = staging.disabled || busy;
  const fitting = files.filter((ref) => fileType(ref.name) === type);
  return (
    <div className={shared.stack}>
      <BodyText size="sm" tone="secondary">
        Tasks no longer give it. Every step that reads {id} reads this {type} instead,
        saved with the workflow and the same on every run.
      </BodyText>
      <Select
        label={`The ${type}`}
        value=""
        placeholder={fitting.length === 0 ? `No ${type} yet` : `Choose a ${type}`}
        options={fitting.map((ref) => ({ value: ref.name, label: ref.name }))}
        disabled={locked}
        onChange={(path) => {
          if (path !== '') onFile(path);
        }}
      />
      {type === 'file' ? (
        <>
          <FileDrop
            label="Or upload one"
            files={[]}
            disabled={locked}
            onChange={(chosen) => {
              const [file] = chosen;
              // A file of the same name is replaced only in its own drawer, or in Files.
              const same = files.some((ref) => ref.name === file?.name);
              setTaken(same && file !== undefined ? file.name : null);
              if (same) return;
              void upload(chosen, (each) => each.name).then((sent) => {
                const [path] = sent ?? [];
                if (path !== undefined) latest.current?.(path);
              });
            }}
          />
          {taken !== null && (
            <p className={classes.problemText} role="alert">
              The workflow already has a file {taken}. Choose it above, or replace it in
              Files.
            </p>
          )}
          <UploadProgress state={state} error={error} />
        </>
      ) : (
        <BodyText size="sm" tone="secondary">
          Upload a folder in Files, then choose it here.
        </BodyText>
      )}
    </div>
  );
}
