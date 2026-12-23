import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Select } from '@/ui/Select';
import { fileToInput, freeName, idOfPath, moveFile, sharedNames } from '../draft/edit';
import { BoxFiles } from './Files';
import { type Staging } from '../draft/staged-upload';
import type { Ref } from '../model';
import { fileType } from '../words';
import classes from './panels.module.css';
import { EditOnly, ReadBy } from './fields';
import type { PanelProps } from './panel';

export function FilePanel({
  workflow,
  path,
  files,
  listed,
  staging,
  change,
  select,
}: Pick<PanelProps, 'workflow' | 'change' | 'select'> & {
  path: string;
  /** The workflow's files and folders, saved and staged. */
  files: Ref[];
  /** Whether the saved files are read yet, so `files` holds every one. */
  listed: boolean;
  staging: Staging;
}) {
  const type = fileType(path);
  const fitting = files.filter((ref) => fileType(ref.name) === type);
  const known = fitting.some((ref) => ref.name === path);
  return (
    <section className={classes.panel} aria-label="The workflow file">
      <BodyText size="sm" tone="secondary">
        A {type} of this workflow: saved with it and with every version it publishes,
        and the same on every run. The task does not give it.
      </BodyText>
      <Select
        label={`The ${type}`}
        value={path}
        options={[
          ...(known ? [] : [{ value: path, label: path }]),
          ...fitting.map((ref) => ({ value: ref.name, label: ref.name })),
        ]}
        onChange={(to) => {
          if (to === path) return;
          change((values) => moveFile(values, path, to));
          select({ kind: 'file', path: to });
        }}
      />
      {listed && !known && (
        <p className={classes.problemText}>
          {path} is not among this workflow’s files yet. Upload it below, or choose
          another.
        </p>
      )}
      <ReadBy workflow={workflow} source={{ kind: 'workflow', name: path }} />
      <EditOnly>
        <BoxFiles key={path} path={path} staging={staging} />
        <div>
          <Button
            size="xs"
            variant="secondary"
            onClick={() => {
              const id = freeName(idOfPath(path), sharedNames(workflow), '_');
              change((values) => fileToInput(values, path, id, type));
              select({ kind: 'input', id });
            }}
          >
            Let the task supply it instead
          </Button>
        </div>
      </EditOnly>
    </section>
  );
}
