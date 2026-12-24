import { Input } from '@mantine/core';
import { useId, useState, type ComponentProps, type DragEvent } from 'react';
import { Button } from './Button';
import { Progress } from './Progress';
import classes from './FileDrop.module.css';

function hintOf(several: boolean, description = ''): string {
  const what = several
    ? 'Drop files here or choose them.'
    : 'Drop a file here or choose one.';
  return `${what} ${description}`.trim();
}

/**
 * The browser's own file input, hidden but kept in the tab order, so Tab and
 * Enter reach the picker. It is emptied after each choice, so the same file
 * can be chosen again.
 */
function FileInput({
  onTake,
  ...input
}: { onTake: (files: File[]) => void } & ComponentProps<'input'>) {
  return (
    <input
      {...input}
      type="file"
      className={classes.input}
      onChange={(event) => {
        onTake(Array.from(event.currentTarget.files ?? []));
        event.currentTarget.value = '';
      }}
    />
  );
}

/** `accept` only narrows the picker: a dropped file is not held to it. */
export function FileDrop({
  label,
  description,
  error,
  accept,
  multiple = false,
  keepSameNames,
  folder = false,
  pathOf = (file) => file.name,
  files,
  onChange,
  progressOf,
  disabled = false,
  layout,
}: {
  label: string;
  description?: string;
  error?: string;
  accept?: string;
  multiple?: boolean;
  /** A file keeps its place when another of its name is chosen after it, which else replaces it. */
  keepSameNames?: boolean;
  folder?: boolean;
  pathOf?: (file: File) => string;
  files: File[];
  onChange: (files: File[]) => void;
  progressOf?: (file: File) => number | null;
  disabled?: boolean;
  layout?: 'compact' | 'button';
}) {
  const [dragging, setDragging] = useState(false);
  const hint = useId();
  const problem = useId();
  const several = multiple || folder;

  const take = (chosen: File[]) => {
    if (disabled || chosen.length === 0) return;
    if (!several) {
      onChange(chosen.slice(0, 1));
      return;
    }
    const paths = new Set(keepSameNames ? [] : chosen.map(pathOf));
    onChange([...files.filter((file) => !paths.has(pathOf(file))), ...chosen]);
  };

  const over = (event: DragEvent) => {
    event.preventDefault();
    if (!disabled) setDragging(true);
  };

  const drop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    take(Array.from(event.dataTransfer.files));
  };

  return (
    <div className={classes.field} data-layout={layout}>
      <label
        className={classes.zone}
        data-layout={layout}
        data-dragging={dragging || undefined}
        data-disabled={disabled || undefined}
        onDragOver={over}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
      >
        {layout !== 'compact' && <span className={classes.label}>{label}</span>}
        {layout !== 'button' && (
          <span id={hint} className={classes.hint}>
            {hintOf(several, description)}
          </span>
        )}
        <FileInput
          aria-label={label}
          aria-describedby={error === undefined ? hint : `${hint} ${problem}`}
          aria-invalid={error !== undefined}
          accept={accept}
          multiple={several}
          disabled={disabled}
          onTake={take}
        />
      </label>
      {layout === 'button' && (
        <span id={hint} className={classes.hint}>
          {description}
        </span>
      )}
      {error !== undefined && <Input.Error id={problem}>{error}</Input.Error>}
      {folder && layout !== 'compact' && (
        <FolderChoice label={label} disabled={disabled} onTake={take} />
      )}
      <ChosenFiles
        label={`${label}: files chosen`}
        files={files}
        pathOf={pathOf}
        progressOf={progressOf}
        disabled={disabled}
        onChange={onChange}
      />
    </div>
  );
}

function FolderChoice({
  label,
  disabled,
  onTake,
}: {
  label: string;
  disabled: boolean;
  onTake: (files: File[]) => void;
}) {
  return (
    <label className={classes.folder} data-disabled={disabled || undefined}>
      Or choose a folder
      <FileInput
        aria-label={`${label}: a folder`}
        ref={(node) => {
          if (node !== null) node.webkitdirectory = true;
        }}
        multiple
        disabled={disabled}
        onTake={onTake}
      />
    </label>
  );
}

function ChosenFiles({
  label,
  files,
  pathOf,
  progressOf,
  disabled,
  onChange,
}: {
  label: string;
  files: File[];
  pathOf: (file: File) => string;
  progressOf?: (file: File) => number | null;
  disabled: boolean;
  onChange: (files: File[]) => void;
}) {
  if (files.length === 0) return null;
  return (
    <ul className={classes.files} aria-label={label}>
      {files.map((file, at) => {
        const progress = progressOf?.(file) ?? null;
        const path = pathOf(file);
        return (
          <li key={`${path} ${String(at)}`} className={classes.file}>
            <span className={classes.name}>{path}</span>
            {progress !== null ? (
              <div className={classes.progress}>
                <Progress value={progress} label={`${path} sent`} />
              </div>
            ) : (
              <Button
                size="xs"
                variant="secondary"
                label={`Remove ${path}`}
                disabled={disabled}
                onClick={() => onChange(files.filter((kept) => kept !== file))}
              >
                Remove
              </Button>
            )}
          </li>
        );
      })}
    </ul>
  );
}
