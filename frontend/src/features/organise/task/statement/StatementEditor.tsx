import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { queryView } from '@/api/query';
import { toApiError } from '@/api/problem';
import type { FileContent, TreeEntry } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { UnsavedNote } from '@/ui/UnsavedNote';
import { Button } from '@/ui/Button';
import { Markdown } from '@/ui/Markdown';
import { CodeEditor } from '@/ui/CodeEditor';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import type { TaskWhere } from '@/lib/task-pictures';
import { KeptText } from '../../shared/KeptText';
import { UploadedFile } from '../files/UploadedFile';
import { fileQuery, taskParams, treeQuery, type TaskPlace } from '../../shared/place';
import { useEditedText } from '../use-edited-text';
import { useOwnRead } from '../../shared/use-own-read';
import { tokenNow } from '../../shared/use-task-upload';
import { useTaskSave, writtenBy, type TaskSave } from '../use-task-save';
import { TaskSaveAnswer } from '../TaskSaveAnswer';
import { sourceOf, type PlannedChange } from '../files/planned';
import { AddPicture } from './AddPicture';
import { StatementPictures } from './StatementPictures';
import { picturesNamed, type StagedPicture } from './statement-pictures';
import classes from '../../shared/forms.module.css';

const PATH = 'statement.md';

/**
 * The task's files under `public/`, its pictures; null while they are read.
 * A file whose name starts with a dot, such as the `.gitkeep` an older task
 * kept the folder with, is no picture and is left out.
 */
function usePublicFiles(place: TaskPlace): TreeEntry[] | null {
  const read = useQuery({ ...treeQuery(place, 'public'), retry: false });
  if (read.isPending) return null;
  return (read.data ?? []).filter(
    (entry) => !(entry.path.split('/').at(-1) ?? '').startsWith('.'),
  );
}

function letGo(pictures: StagedPicture[]) {
  for (const picture of pictures) {
    if (picture.kind === 'add') URL.revokeObjectURL(picture.url);
  }
}

/** The text the last save wrote, or null when none has. */
function textWritten(state: TaskSave['state']): string | null {
  const change = writtenBy(state)?.planned.find(({ path }) => path === PATH);
  return change !== undefined && 'text' in change ? change.text : null;
}

/**
 * `statement.md`, the text contestants read, beside the same rendering their
 * task page gives it. A picture added or taken out waits for the statement's
 * save, drawn meanwhile from its own bytes, and that one save writes the
 * statement and every picture together, so a picture never publishes on its
 * own. The statement is the task admin's, so a manager reads it here and
 * changes nothing.
 */
export function StatementEditor({
  place,
  admin,
  onDirty,
}: {
  place: TaskPlace;
  admin: boolean;
  onDirty: (dirty: boolean) => void;
}) {
  const query = useOwnRead(fileQuery(place, PATH));
  const saved = usePublicFiles(place);
  /** The organiser's own text, kept beside theirs to copy from once they go on from it. */
  const [kept, setKept] = useState<string | null>(null);
  const [pictures, setPictures] = useState<StagedPicture[]>([]);
  const staged = useRef(pictures);
  useEffect(() => {
    staged.current = pictures;
  }, [pictures]);
  useEffect(() => () => letGo(staged.current), []);
  /** The text and pictures last sent, the text kept to copy from when theirs is kept instead. */
  const sent = useRef<{ content: string; pictures: StagedPicture[] }>(null);
  const saving = useTaskSave(place, () => {
    const went = sent.current?.pictures ?? [];
    letGo(went);
    setPictures((before) => before.filter((picture) => !went.includes(picture)));
  });
  const { state } = saving;
  /** How many times theirs was taken in place of what was typed here. */
  const [taken, setTaken] = useState(0);

  const send = (content: string, token: string) => {
    sent.current = { content, pictures };
    const planned: PlannedChange[] = [
      { path: PATH, token, text: content },
      ...pictures.map((picture): PlannedChange => {
        const path = `public/${picture.name}`;
        return picture.kind === 'remove'
          ? { path, token: picture.token, remove: true }
          : { path, token: null, source: sourceOf(picture.file) };
      }),
    ];
    void saving.send({ planned });
  };

  const goOnFromTheirs = () => {
    if (sent.current !== null) setKept(sent.current.content);
    void query.refetch().then(({ isSuccess }) => {
      if (isSuccess) setTaken((before) => before + 1);
    });
  };

  return (
    <Loaded view={queryView(query)} rows={6}>
      {(file) => {
        if (file.upload) {
          return (
            <UploadedFile
              place={place}
              path={PATH}
              upload={file.upload}
              token={file.token}
            />
          );
        }
        if (file.encoding !== 'utf-8') {
          return (
            <BodyText tone="secondary">
              {PATH} is not text, so it has no preview.
            </BodyText>
          );
        }
        return (
          <div className={classes.form}>
            <Source
              key={taken}
              file={file}
              task={taskParams(place)}
              admin={admin}
              busy={saving.busy}
              asking={state.stage === 'asking'}
              saved={saved}
              written={textWritten(state)}
              pictures={pictures}
              onDirty={onDirty}
              onPictures={(change) =>
                setPictures((before) => {
                  const after = change(before);
                  letGo(before.filter((picture) => !after.includes(picture)));
                  return after;
                })
              }
              onSave={send}
            />
            {kept !== null && (
              <KeptText text={kept} language="markdown" onDone={() => setKept(null)} />
            )}
            <TaskSaveAnswer
              saving={saving}
              onDiscard={() => {
                saving.drop();
                goOnFromTheirs();
              }}
              onResolved={(moved, overwrite) => {
                if (!overwrite.has(PATH) && moved.some(({ path }) => path === PATH))
                  goOnFromTheirs();
              }}
            />
          </div>
        );
      }}
    </Loaded>
  );
}

function Source({
  file,
  task,
  admin,
  busy,
  asking,
  saved,
  written,
  pictures,
  onDirty,
  onPictures,
  onSave,
}: {
  file: FileContent;
  task: TaskWhere;
  admin: boolean;
  busy: boolean;
  /**
   * Whether the save asks before it publishes: its answer sends the text as
   * it was asked about, so it stays so until answered.
   */
  asking: boolean;
  saved: TreeEntry[] | null;
  /** The text the last save wrote, before the statement is read back. */
  written: string | null;
  pictures: StagedPicture[];
  onDirty: (dirty: boolean) => void;
  onPictures: (change: (before: StagedPicture[]) => StagedPicture[]) => void;
  onSave: (content: string, token: string) => void;
}) {
  const edited = useEditedText(file, (read) => read.content, written);
  const { base, text, setText } = edited;
  const changed = edited.changed || pictures.length > 0;
  useEffect(() => onDirty(changed), [changed, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);
  const drawn = useMemo(
    () =>
      new Map(
        pictures.flatMap((picture) =>
          picture.kind === 'add' ? [[picture.name, picture.url] as const] : [],
        ),
      ),
    [pictures],
  );
  const taken = useMemo(
    () =>
      new Set([
        ...(saved ?? []).map((entry) => entry.path.slice('public/'.length)),
        ...pictures.map((picture) => picture.name),
      ]),
    [saved, pictures],
  );
  const named = useMemo(() => picturesNamed(text), [text]);
  const held = busy || asking;
  const [removing, setRemoving] = useState<unknown>(null);

  const remove = (entry: TreeEntry) => {
    setRemoving(null);
    tokenNow({ kind: 'task', ...task }, entry.path)
      .then((token) => {
        if (token === null) return;
        const name = entry.path.slice('public/'.length);
        onPictures((before) => [...before, { kind: 'remove', name, token }]);
      })
      .catch((error: unknown) => setRemoving(error));
  };

  /** A change to the pictures put back; a picture added takes its line with it. */
  const undo = (name: string) => {
    const picture = pictures.find((found) => found.name === name);
    if (picture?.kind === 'add') {
      setText((before) =>
        before.replace(`\n\n${picture.line}\n`, '\n').replace(picture.line, ''),
      );
    }
    onPictures((before) => before.filter((found) => found.name !== name));
  };

  return (
    <>
      <div className={classes.split}>
        <CodeEditor
          label="Statement source"
          value={text}
          onChange={setText}
          language="markdown"
          rows={18}
          readOnly={!admin || held}
        />
        <section className={classes.preview} aria-label="What contestants see">
          <Markdown task={task} staged={drawn}>
            {text}
          </Markdown>
        </section>
      </div>
      {admin && (
        <BodyText tone="secondary">
          A picture shows where the statement has a line such as{' '}
          <code>![What it shows](public/diagram.png)</code>, for a picture saved with
          the task. &ldquo;Add a picture&rdquo; adds one and writes its line for you,
          and both are saved with the statement. A picture from anywhere else shows as a
          link.
        </BodyText>
      )}
      {saved !== null && (
        <StatementPictures
          saved={saved}
          staged={pictures}
          named={named}
          admin={admin}
          disabled={held}
          onRemove={remove}
          onUndo={undo}
        />
      )}
      {removing !== null && (
        <ErrorBlock error={toApiError(removing)} compact heading="Couldn’t remove" />
      )}
      {admin && (
        <>
          <AddPicture
            task={task}
            taken={taken}
            disabled={held || saved === null}
            onStaged={({ name, file: chosen, line }) => {
              setText((before) => `${before.replace(/\n*$/, '')}\n\n${line}\n`);
              onPictures((before) => [
                ...before,
                {
                  kind: 'add',
                  name,
                  file: chosen,
                  line,
                  url: URL.createObjectURL(chosen),
                },
              ]);
            }}
          />
          <Group gap="xs">
            <Button
              loading={busy}
              disabled={!changed || asking}
              onClick={() => onSave(text, base.token)}
            >
              Save statement
            </Button>
            {changed && <UnsavedNote />}
          </Group>
        </>
      )}
    </>
  );
}
