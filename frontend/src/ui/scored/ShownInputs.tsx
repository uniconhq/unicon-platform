import { useRef, useState } from 'react';
import type { RunShown, ShownFile, TaskRun } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { OutLink } from '@/ui/OutLink';
import { groupsOf, pathName, runTitle, shownPath, keyLine } from './scored-text';
import { RunsTable } from './RunsTable';
import classes from './scored.module.css';

/**
 * Where an input shown as a file or a folder is, so the page can list its
 * files when it is opened: a run's, by its entry's `of` and its place
 * there, or a setting the task shows, with neither.
 */
export type FilesAsk = { group: string | null; place: number | null; name: string };

/** Lists the files of a shown input, each by its address at the download door. */
export type ReadFiles = (ask: FilesAsk) => Promise<ShownFile[]>;

/**
 * A shown input that is a file or a folder: its name, and its files once
 * opened, each a download. Without `readFiles` it is its name alone.
 */
function OpenFiles({
  label,
  value,
  ask,
  readFiles,
}: {
  /** What its files are called, where its name alone is shared by others on the page. */
  label: string;
  value: { path: string; folder: boolean };
  ask: FilesAsk;
  readFiles?: ReadFiles;
}) {
  const [files, setFiles] = useState<ShownFile[] | null>(null);
  const [failed, setFailed] = useState<unknown>(null);
  const asked = useRef(false);
  const shown = pathName(value);
  if (readFiles === undefined) return <BodyText>{shown}</BodyText>;
  if (files !== null) {
    if (files.length === 0)
      return <BodyText tone="secondary">{`${shown} is empty.`}</BodyText>;
    return (
      <ul className={classes.files} aria-label={label}>
        {files.map((file) => (
          <li key={file.download}>
            <OutLink href={file.download}>{file.path ?? shown}</OutLink>
          </li>
        ))}
      </ul>
    );
  }
  return (
    <>
      <Button
        size="xs"
        variant="secondary"
        label={label}
        onClick={() => {
          if (asked.current) return;
          asked.current = true;
          void readFiles(ask)
            .then((found) => {
              setFailed(null);
              setFiles(found);
            })
            .catch((error: unknown) => {
              asked.current = false;
              setFailed(error);
            });
        }}
      >
        {shown}
      </Button>
      {failed !== null && (
        <ErrorBlock error={failed} compact heading="These files could not be listed" />
      )}
    </>
  );
}

/**
 * The task's settings a page shows, by name: a number or text as it is, and
 * a file or a folder by its name, its files listed when it is opened.
 */
export function ShownInputs({
  inputs,
  readFiles,
}: {
  inputs: Record<string, unknown>;
  readFiles?: ReadFiles;
}) {
  const entries = Object.entries(inputs);
  if (entries.length === 0) return null;
  return (
    <dl className={classes.metrics} aria-label="Inputs">
      {entries.map(([name, value]) => {
        const path = shownPath(value);
        return (
          <div key={name} className={classes.metric}>
            <dt>{name}</dt>
            <dd>
              {path === null ? (
                String(value)
              ) : (
                <OpenFiles
                  label={`Files of ${name}`}
                  value={path}
                  ask={{ group: null, place: null, name }}
                  readFiles={readFiles}
                />
              )}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

/** What sets a run apart, in a line, and each input it shows as a file or folder. */
export function RunInputs({
  run,
  readFiles,
}: {
  run: { group: string; place: number; key: RunShown['key'] };
  readFiles?: ReadFiles;
}) {
  const line = keyLine(run.key);
  const files = Object.entries(run.key).flatMap(([name, value]) => {
    const path = shownPath(value);
    return path === null ? [] : [{ name, path }];
  });
  return (
    <>
      {line !== '' && <BodyText>{line}</BodyText>}
      {readFiles !== undefined &&
        files.map(({ name, path }) => (
          <OpenFiles
            key={name}
            label={`Files of ${name}, ${run.group} ${runTitle(run)}`}
            value={path}
            ask={{ group: run.group, place: run.place, name }}
            readFiles={readFiles}
          />
        ))}
    </>
  );
}

/**
 * What a task's page shows before any submission: the settings its show
 * names, and each run an entry names with the inputs it names, under the
 * entry's `of`. Nothing when it shows neither.
 */
export function ShownTask({
  runs,
  inputs,
  readFiles,
}: {
  runs: TaskRun[];
  inputs: Record<string, unknown>;
  readFiles?: ReadFiles;
}) {
  if (runs.length === 0 && Object.keys(inputs).length === 0) return null;
  return (
    <div className={classes.stack}>
      <ShownInputs inputs={inputs} readFiles={readFiles} />
      {groupsOf(runs).map((group) => (
        <RunsTable
          key={group.name}
          group={group.name}
          runs={group.runs}
          keyOf={(run) => String(run.place)}
          columns={[
            { title: 'Run', cell: (run) => runTitle(run) },
            {
              title: 'Input',
              cell: (run) => <RunInputs run={run} readFiles={readFiles} />,
            },
          ]}
        />
      ))}
    </div>
  );
}
