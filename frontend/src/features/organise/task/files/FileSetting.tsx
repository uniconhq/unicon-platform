import { useState, type ReactNode } from 'react';
import type { DeclaredInput, TreeEntry } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Chip } from '@/ui/Chip';
import { FileDrop } from '@/ui/FileDrop';
import { InfoTip } from '@/ui/InfoTip';
import { Group, Stack } from '@/ui/layout';
import { formatSize } from '@/lib/size';
import { lastPart } from '@/lib/last-part';
import { SavedEntry } from '../../shared/FilePreview';
import type { TaskPlace } from '../../shared/place';
import { useOpenUploads } from '../../shared/use-open-uploads';
import { useNamed } from './named-file';
import type { Spot } from './spots';
import {
  uploadFits,
  waitingAt,
  type FileChoices,
  type StagedFile,
} from './staged-files';
import classes from '../task.module.css';

/**
 * A setting of the task that is a file or a folder, such as a checker or a
 * data folder: what it names now, with View to read it and Replace to
 * choose another, or a box to choose its file when it names none. A file
 * chosen waits for the task's save, which writes it under its own name and
 * points the setting at it; Undo puts the setting back. A big
 * file goes through the upload door at the save, as a run's file does. A file
 * the door holds for this setting from a save that never happened is offered
 * as Use uploaded, which waits for the save as a file chosen does.
 */
export function FileSetting({
  files,
  spot,
  declared,
  label,
  value,
  hint,
  onClear,
  disabled,
}: {
  files: FileChoices;
  spot: Spot;
  declared: DeclaredInput;
  label: string;
  value: string;
  /** What to know while choosing, such as that the setting is required. */
  hint?: string;
  /** Leaves an optional setting empty; none for a required one. */
  onClear: (() => void) | null;
  disabled: boolean;
}) {
  const waiting = waitingAt(files.files, spot, value);
  const folder = declared.type === 'folder';
  // Only someone who may change the setting is offered an upload for it.
  const uploads = useOpenUploads(files.place, !disabled);
  const stored = (uploads.data ?? []).filter(
    (row) => row.status === 'stored' && uploadFits(declared, row.path),
  );
  const drop = (words: string) => (
    <FileDrop
      label={`${label}: ${words}`}
      folder={folder}
      files={[]}
      onChange={(chosen) => {
        if (chosen.length > 0) files.choose(spot, { files: chosen, folder });
      }}
      disabled={disabled}
    />
  );

  return (
    <Stack gap={6}>
      <Group gap={4} wrap="nowrap">
        <span className={classes.settingTitle}>{label}</span>
        {declared.help !== null && <InfoTip about={label}>{declared.help}</InfoTip>}
      </Group>
      {waiting !== undefined ? (
        <WaitingFile
          waiting={waiting}
          label={label}
          onUndo={disabled ? null : () => files.undo(spot)}
        />
      ) : value === '' ? (
        <>
          {hint !== undefined && <BodyText tone="secondary">{hint}</BodyText>}
          {!disabled && drop(folder ? 'choose its files' : 'choose its file')}
        </>
      ) : (
        <NamedNow
          place={files.place}
          value={value}
          label={label}
          noun={folder ? 'folder' : 'file'}
          replacement={disabled ? null : drop(folder ? 'a new folder' : 'a new file')}
          onClear={disabled ? null : onClear}
        />
      )}
      {waiting === undefined &&
        !disabled &&
        stored.map((row) => {
          const offered = `Use uploaded: ${lastPart(row.path)}, ${formatSize(row.size)}`;
          return (
            <Group key={row.id} gap="xs">
              <Button
                size="xs"
                variant="secondary"
                onClick={() => files.chooseUpload(spot, row)}
                label={`${offered}, for ${label}`}
              >
                {offered}
              </Button>
            </Group>
          );
        })}
    </Stack>
  );
}

/** A file waiting for the task's save, marked as a picture waiting for it is. */
function WaitingFile({
  waiting,
  label,
  onUndo,
}: {
  waiting: StagedFile;
  label: string;
  /** Null for who may not. */
  onUndo: (() => void) | null;
}) {
  return (
    <Group gap="xs">
      <BodyText>{waiting.summary}</BodyText>
      {waiting.was === '' ? (
        <Chip tone="live">New</Chip>
      ) : (
        <Chip tone="warn">Replaced</Chip>
      )}
      {onUndo !== null && (
        <Button
          size="xs"
          variant="secondary"
          onClick={onUndo}
          label={`Undo the new file of ${label}`}
        >
          Undo
        </Button>
      )}
    </Group>
  );
}

/** What is at `value` in the task, in words, `named` as its listing gives it. */
function saidOf(value: string, noun: string, named: TreeEntry | null | undefined) {
  const name = lastPart(value.replace(/\/$/, ''));
  if (named === undefined) return name;
  if (named === null) return `The task has no ${noun} at ${value}.`;
  if (named.kind === 'directory') return `${name}, a folder`;
  return `${name}, ${formatSize(named.upload?.size ?? named.size ?? 0)}`;
}

/** The file or folder a setting names, to read, replace or leave out. */
function NamedNow({
  place,
  value,
  label,
  noun,
  replacement,
  onClear,
}: {
  place: TaskPlace;
  value: string;
  label: string;
  noun: 'file' | 'folder';
  /** The box another is chosen with, null for who may not. */
  replacement: ReactNode;
  onClear: (() => void) | null;
}) {
  const named = useNamed(place, value);
  const [viewing, setViewing] = useState(false);
  const [replacing, setReplacing] = useState(false);
  return (
    <>
      <Group gap="xs">
        <BodyText>{saidOf(value, noun, named)}</BodyText>
        {named && (
          <Button
            size="xs"
            variant="secondary"
            aria-expanded={viewing}
            onClick={() => setViewing(!viewing)}
            label={`${viewing ? 'Hide' : 'View'} ${label}`}
          >
            {viewing ? 'Hide' : 'View'}
          </Button>
        )}
        {replacement !== null && (
          <Button
            size="xs"
            variant="secondary"
            aria-expanded={replacing}
            onClick={() => setReplacing(!replacing)}
            label={`Replace ${label}`}
          >
            Replace
          </Button>
        )}
        {onClear !== null && (
          <Button
            size="xs"
            variant="secondary"
            onClick={onClear}
            label={`Use no ${noun} for ${label}`}
          >
            Use none
          </Button>
        )}
      </Group>
      {viewing && named && <SavedEntry place={place} entry={named} title={label} />}
      {replacing && replacement}
    </>
  );
}
