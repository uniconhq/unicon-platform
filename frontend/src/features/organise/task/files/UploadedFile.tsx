import { useState } from 'react';
import type { UploadInfo } from '@/api/schema';
import { formatSize } from '@/lib/size';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Group } from '@/ui/layout';
import { usePlaceMay } from '../../shared/may';
import type { TaskPlace } from '../../shared/place';
import { TaskUpload } from './TaskUpload';
import classes from '../../shared/files.module.css';

/**
 * A file that is an upload, never shown in an editor, since its commit holds
 * a pointer to the bytes and typing over it would commit text where the
 * pointer belongs. A manager of the task changes it by uploading it again at
 * the same path with its `token`.
 */
export function UploadedFile({
  place,
  path,
  upload,
  token,
  label = `Uploaded ${path}`,
}: {
  place: TaskPlace;
  path: string;
  upload: UploadInfo;
  /** The token the file was read at, or null for an older version. */
  token: string | null;
  /** What the section is named, such as the version it is the file at. */
  label?: string;
}) {
  const may = usePlaceMay(place);
  const [again, setAgain] = useState(false);
  const manages = token !== null && may.manage;

  return (
    <section className={classes.editor} aria-label={label}>
      <BodyText mono>{path}</BodyText>
      <dl className={classes.facts}>
        <dt>Uploaded file</dt>
        <dd>
          {formatSize(upload.size)}
          {upload.size >= 1024 && ` (${upload.size.toLocaleString()} bytes)`}
        </dd>
        <dt>SHA-256</dt>
        <dd className={classes.digest}>{upload.digest}</dd>
      </dl>
      <BodyText tone="secondary">
        It was uploaded, so it is shown by its size rather than opened as text.
        {token !== null && ' To change it, upload it again.'}
      </BodyText>
      {manages && !again && (
        <Group gap="xs">
          <Button variant="secondary" onClick={() => setAgain(true)}>
            Upload again
          </Button>
        </Group>
      )}
      {token !== null && again && (
        <TaskUpload
          place={place}
          again={{ path, token }}
          onClose={() => setAgain(false)}
        />
      )}
    </section>
  );
}
