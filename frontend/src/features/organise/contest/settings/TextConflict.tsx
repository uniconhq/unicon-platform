import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { queryView } from '@/api/query';
import type { FileContent } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { CodeEditor, type CodeLanguage } from '@/ui/CodeEditor';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { useFocusOnShow } from '@/lib/use-focus-on-show';
import { fileQuery, type Place } from '../../shared/place';
import shared from '../../shared/organise.module.css';
import classes from '../../shared/files.module.css';

/**
 * What a save of a text file someone else saved first turns into: both
 * versions side by side, nothing saved yet. They go on from theirs, keeping
 * their own text beside it to copy what they want across, which merges the
 * two by hand; or save theirs over, after a warning. A form's settings are
 * read again instead.
 */
export function TextConflict({
  place,
  path,
  what,
  mine,
  language,
  busy,
  onOverwrite,
  onTakeTheirs,
}: {
  place: Place;
  path: string;
  /** What the text is, as the page names it: "the statement", "these settings". */
  what: string;
  mine: string;
  language: CodeLanguage;
  busy: boolean;
  /** Save `mine` over their version, read with the token it is now at. */
  onOverwrite: (theirs: FileContent) => void;
  onTakeTheirs: () => void;
}) {
  const panel = useFocusOnShow<HTMLDivElement>();
  const [warning, setWarning] = useState(false);
  const { queryKey, queryFn } = fileQuery(place, path);
  const theirs = queryView(
    useQuery({ queryKey: [...queryKey, 'theirs'], queryFn, staleTime: 0, gcTime: 0 }),
  );

  return (
    <div ref={panel} className={shared.panel} role="alert" tabIndex={-1}>
      <BodyText>Someone else changed {what} since you opened it.</BodyText>
      <BodyText tone="secondary">
        Nothing was saved. Their version is on the left and yours on the right. Continue
        from theirs and copy in what you want to keep of yours, or save yours over
        theirs.
      </BodyText>
      <Loaded view={theirs} rows={6}>
        {(file) => (
          <>
            <div className={classes.sides}>
              <CodeEditor
                label="Their version, as it is now"
                value={file.encoding === 'utf-8' ? file.content : ''}
                language={language}
                rows={12}
                readOnly
              />
              <CodeEditor
                label="Your version"
                value={mine}
                language={language}
                rows={12}
                readOnly
              />
            </div>
            <Group gap="xs">
              <Button onClick={onTakeTheirs}>Continue from theirs</Button>
              <Button variant="danger" disabled={busy} onClick={() => setWarning(true)}>
                Save yours over theirs
              </Button>
            </Group>
            <ConfirmDialog
              opened={warning}
              onClose={() => setWarning(false)}
              title="Save yours over theirs?"
              confirm="Save yours over theirs"
              variant="danger"
              loading={busy}
              onConfirm={() => {
                setWarning(false);
                onOverwrite(file);
              }}
            >
              <BodyText>
                Their change to {what} is thrown away, and yours is saved in its place.
                Theirs is still kept among the earlier versions.
              </BodyText>
            </ConfirmDialog>
          </>
        )}
      </Loaded>
    </div>
  );
}
