import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiClient } from '@/api/client';
import { byPlace } from '@/api/place';
import { toApiError } from '@/api/problem';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { fileQuery, staleAfterWrite, type Place } from './place';
import { SaveOutcome, type Outcome } from './SaveOutcome';

/** What a restore sends besides the version, as a save's question asks. */
type Flags = { confirm: boolean; asked?: string; keep_as_draft: boolean };

/**
 * A version written back as a new change: the contest's settings by their
 * rollback, against the token they have now, or the whole task by its
 * restore; then every read the write moves is made stale.
 */
function useRestore(place: Place) {
  const queryClient = useQueryClient();
  return async (version: string, flags: Flags): Promise<Outcome<Flags>> => {
    let outcome: Outcome<Flags>;
    try {
      outcome = await byPlace(place, {
        contest: async (at): Promise<Outcome<Flags>> => {
          const now = await queryClient.fetchQuery({
            ...fileQuery(place, 'contest.yaml'),
            staleTime: 0,
          });
          const { data } = await apiClient.POST(
            '/api/v1/orgs/{org}/contests/{contest}/files/{path}/rollback',
            {
              params: { path: { ...at, path: 'contest.yaml' } },
              body: {
                version,
                token: now.token,
                confirm: flags.confirm,
                asked: flags.asked,
              },
            },
          );
          if (data === undefined)
            throw new Error('The restore got no answer. Try again.');
          return { kind: 'written', version: data.version, notes: data.notes };
        },
        task: async (at) => {
          const { data } = await apiClient.POST(
            '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/restore',
            { params: { path: at }, body: { version, ...flags } },
          );
          if (data === undefined)
            throw new Error('The restore got no answer. Try again.');
          return { kind: 'saved', result: data };
        },
      });
    } catch (caught) {
      return { kind: 'refused', error: toApiError(caught), body: flags };
    }
    await Promise.all(
      staleAfterWrite(place).map((queryKey) =>
        queryClient.invalidateQueries({ queryKey }),
      ),
    );
    return outcome;
  };
}

/**
 * "Restore this version", answered as a save is: the server asks first
 * while the contest runs, a task's restore may be kept as a draft, and the
 * answer shows below the button.
 */
export function RestoreVersion({
  place,
  version,
  label,
}: {
  place: Place;
  version: string;
  /** What the button is called for a screen reader, naming the version. */
  label: string;
}) {
  const restore = useRestore(place);
  const [outcome, setOutcome] = useState<Outcome<Flags> | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (flags: Flags) => {
    setBusy(true);
    setOutcome(null);
    setOutcome(await restore(version, flags));
    setBusy(false);
  };
  const close = () => setOutcome(null);
  return (
    <>
      <Button
        size="xs"
        variant="secondary"
        label={label}
        loading={busy}
        onClick={() => void run({ confirm: false, keep_as_draft: false })}
      >
        Restore this version
      </Button>
      {outcome?.kind === 'refused' && outcome.error.code === 'conflict' ? (
        <div role="alert">
          <BodyText>
            Someone saved a change meanwhile, so nothing was restored. Restore again to
            put this version back over it.
          </BodyText>
        </div>
      ) : (
        outcome !== null && (
          <SaveOutcome
            outcome={outcome}
            onConfirm={(_, asked) =>
              void run({ confirm: true, asked, keep_as_draft: false })
            }
            onKeepAsDraft={
              place.kind === 'task'
                ? () => void run({ confirm: false, keep_as_draft: true })
                : undefined
            }
            onCancel={close}
            onReload={close}
          />
        )
      )}
    </>
  );
}
