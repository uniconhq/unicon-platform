import { useQueryClient } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { useUnsavedForms } from '@/lib/unsaved';
import { fileQuery, useReadAfterWrite, type ContestPlace } from '../../shared/place';
import { SaveAnswer } from '../../shared/SaveAnswer';
import { useSave } from '../../shared/use-save';
import { SavedVersion } from './SavedVersion';

/**
 * The settings as they were at `version`, written back as a new change
 * against the token they have now. A task's version is restored by the
 * task's one save.
 */
export function RestoreVersion({
  place,
  version,
  label,
}: {
  place: ContestPlace;
  version: string;
  /** What the button is called for a screen reader, naming the version. */
  label: string;
}) {
  const queryClient = useQueryClient();
  const readAgain = useReadAfterWrite(place);
  const { org, contest } = place;
  // The forms on the page start again from the settings once they are restored.
  const unsaved = useUnsavedForms().size > 0;
  const save = useSave({
    write: async (version: string, { answer }) => {
      const now = await queryClient.query({
        ...fileQuery(place, 'contest.yaml'),
        staleTime: 0,
      });
      const { data } = await apiClient.POST(
        '/api/v1/orgs/{org}/contests/{contest}/files/{path}/rollback',
        {
          params: { path: { org, contest, path: 'contest.yaml' } },
          body: { version, token: now.token, confirm: false, ...answer },
        },
      );
      if (data === undefined) throw new Error('The restore got no answer. Try again.');
      return data;
    },
    after: () => readAgain(),
  });
  return (
    <>
      <Button
        size="xs"
        variant="secondary"
        label={label}
        loading={save.busy}
        refused={
          unsaved
            ? 'Save your changes on this page first. Restoring a version would lose them.'
            : null
        }
        onClick={() => void save.send(version)}
      >
        Restore this version
      </Button>
      {save.state.stage === 'conflict' ? (
        <div role="alert">
          <BodyText>
            Someone saved a change meanwhile, so nothing was restored. Restore again to
            put this version back over it.
          </BodyText>
        </div>
      ) : save.state.stage === 'asking' && unsaved ? null : (
        <SaveAnswer
          save={save}
          saved={(written) => <SavedVersion {...written} />}
          onReload={save.drop}
        />
      )}
    </>
  );
}
