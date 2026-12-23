import { useState } from 'react';
import { $api, queryView } from '@/api/query';
import type { FileContent } from '@/api/schema';
import { UnsavedNote } from '@/ui/UnsavedNote';
import { Button } from '@/ui/Button';
import { CodeEditor } from '@/ui/CodeEditor';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { DefinitionErrors } from '../../shared/DefinitionErrors';
import { KeptText } from '../../shared/KeptText';
import { usePlaceMay } from '../../shared/may';
import { contestPlaceOf } from '../../shared/opened-field';
import { fileQuery, useReadAfterWrite, type ContestPlace } from '../../shared/place';
import { definitionErrorsOf } from '../../shared/refusals';
import { SaveAnswer } from '../../shared/SaveAnswer';
import { useOwnRead } from '../../shared/use-own-read';
import { useSave } from '../../shared/use-save';
import { SavedVersion } from './SavedVersion';
import { SettingsText } from './SettingsText';
import { TextConflict } from './TextConflict';
import classes from '../../shared/files.module.css';

type TextBody = { content: string; token: string };

/**
 * The contest's settings as they are stored, `contest.yaml`, and, for a
 * manager while the pages cannot read them, as text to fix. The text is saved
 * with the token it was read with, so settings someone else changed in the
 * meantime come back as a conflict.
 *
 * From Save until that fresh read lands the text is read-only and Save is
 * busy: the read replaces the text with the settings as saved, and a second
 * save would carry the old token.
 */
export function StoredSettings({ place }: { place: ContestPlace }) {
  const path = 'contest.yaml';
  const { org, contest } = place;
  const manages = usePlaceMay(place).manage;
  const query = useOwnRead(fileQuery(place, path));
  const readAgain = useReadAfterWrite(place);
  const write = $api.useMutation(
    'put',
    '/api/v1/orgs/{org}/contests/{contest}/files/{path}',
  );
  const save = useSave({
    write: ({ content, token }: TextBody, { answer }) =>
      write.mutateAsync({
        params: { path: { org, contest, path } },
        body: { content, token, encoding: 'utf-8', confirm: false, ...answer },
      }),
    after: () => readAgain(),
  });
  const { state } = save;
  /** The organiser's own text, kept beside theirs to copy from once they go on from it. */
  const [kept, setKept] = useState<string | null>(null);
  /** Set by Reload, so the text read again takes the focus. */
  const [focusText, setFocusText] = useState(false);

  const send = (body: TextBody) => {
    setFocusText(false);
    void save.send(body);
  };
  const reload = () => {
    save.drop();
    setFocusText(true);
    void query.refetch();
  };

  return (
    <Loaded view={queryView(query)} rows={6}>
      {(file) => (
        <div className={classes.editor}>
          <SettingsText
            place={place}
            file={file}
            manages={manages}
            editor={
              <TextEditor
                key={file.token}
                file={file}
                busy={save.busy}
                asking={state.stage === 'asking'}
                autoFocus={focusText}
                onSave={(content) => send({ content, token: file.token })}
              />
            }
          />
          {kept !== null && (
            <KeptText text={kept} language="yaml" onDone={() => setKept(null)} />
          )}
          {state.stage === 'conflict' ? (
            <TextConflict
              place={place}
              path={path}
              what="these settings"
              mine={state.body.content}
              language="yaml"
              busy={save.busy}
              onTakeTheirs={() => {
                setKept(state.body.content);
                reload();
              }}
              onOverwrite={(theirs) =>
                send({ content: state.body.content, token: theirs.token })
              }
            />
          ) : (
            <SaveAnswer
              save={save}
              saved={(written) => <SavedVersion {...written} />}
              problems={(error) => (
                <DefinitionErrors
                  errors={definitionErrorsOf(error)}
                  placeOf={contestPlaceOf(org, contest)}
                />
              )}
              onReload={reload}
            />
          )}
        </div>
      )}
    </Loaded>
  );
}

/**
 * Keyed by the token the text was read at, so a reload or a save's fresh read
 * starts it again from the file, and nothing else does: a refused save keeps
 * every character typed.
 */
function TextEditor({
  file,
  busy,
  asking,
  autoFocus,
  onSave,
}: {
  file: FileContent;
  busy: boolean;
  /**
   * Whether the save asks before it publishes: its answer sends the text as
   * it was asked about, so it stays so until answered.
   */
  asking: boolean;
  autoFocus: boolean;
  onSave: (content: string) => void;
}) {
  const [text, setText] = useState(file.content);
  const changed = text !== file.content;

  return (
    <>
      <CodeEditor
        label={file.path}
        value={text}
        onChange={setText}
        language="yaml"
        rows={18}
        readOnly={busy || asking}
        autoFocus={autoFocus}
      />
      <Group gap="xs">
        <Button
          loading={busy}
          disabled={!changed || asking}
          onClick={() => onSave(text)}
        >
          Save
        </Button>
        {changed && <UnsavedNote />}
      </Group>
      <LeaveGuard dirty={changed} what="Your changes to the settings" />
    </>
  );
}
