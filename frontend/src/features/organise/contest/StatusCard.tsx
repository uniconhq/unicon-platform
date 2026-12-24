import { ReadOnlyAt } from '../shared/ReadOnlyAt';
import type { ApiError } from '@/api/problem';
import { useState, type ReactNode } from 'react';
import { useServerClock } from '@/api/use-server-time';
import type { Blocker } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { standingOf } from '../shared/contest-state';
import { taskPath } from '@/lib/organiser-paths';
import { contestSectionPath, taskCardPath } from '@/lib/sections';
import { formatDateTime } from '@/lib/time';
import { DefinitionErrors } from '../shared/DefinitionErrors';
import { SaveAnswer } from '../shared/SaveAnswer';
import { definitionErrorsOf } from '../shared/refusals';
import type { ContestValues } from '../shared/contest-values';
import { isoOf } from '../shared/times';
import { writeAt } from '../shared/values';
import { usePlaceMay } from '../shared/may';
import { FieldBox } from '../shared/FieldBox';
import { contestPlaceOf, useOpenedField } from '../shared/opened-field';
import { useContestSave } from '../shared/use-contest-save';
import { contestPlace, placeHref } from '../shared/contest-places';
import { useContestSettings } from '../shared/contest-settings';
import { visibilitySentence } from './words';
import shared from '../shared/organise.module.css';
import type { ProblemPath } from '../shared/problem-path';
import { Checklist, StatusBox, type Check } from '../shared/Status';

function when(local: string): string {
  return Number.isNaN(Date.parse(local))
    ? 'at a time not set yet'
    : formatDateTime(local);
}

function dated(values: ContestValues) {
  const state =
    values.state === 'published' || values.state === 'archived'
      ? values.state
      : 'draft';
  return {
    state,
    start: isoOf(values.start) ?? '',
    end: isoOf(values.end) ?? '',
  } as const;
}

function fixedAt(org: string, contest: string, { task, card }: Blocker): string {
  if (card === 'tasks') return placeHref(org, contest, contestPlace(['tasks']));
  if (card === 'entry') return contestSectionPath(org, contest, 'entry');
  if (task === null) return contestSectionPath(org, contest, 'settings');
  return card === null
    ? taskPath(org, contest, task)
    : taskCardPath(org, contest, task, card);
}

function checksOf(org: string, contest: string, opening: Blocker[]): Check[] {
  return opening.map((blocker) => ({
    key: blocker.text,
    ok: false,
    text: blocker.text,
    to: fixedAt(org, contest, blocker),
  }));
}

function openingSentences(values: ContestValues, now: Date): string[] {
  const registration =
    values.opens !== '' && Date.parse(values.opens) > now.getTime()
      ? `Registration opens ${when(values.opens)}.`
      : 'Registration opens now.';
  const starts =
    Date.parse(values.start) > now.getTime()
      ? `It starts ${when(values.start)}.`
      : `It has started already, and runs until ${when(values.end)}.`;
  return [visibilitySentence(values.visibility), registration, starts];
}

type Ask = 'open' | 'draft' | 'archive' | null;

/**
 * A refusal about this card's own setting (a contest that has started never
 * goes back to draft), as its sentences alone, here where the button was;
 * null for any other refusal, which says where each problem is.
 */
function ownRefusals(error: ApiError) {
  const errors = definitionErrorsOf(error);
  if (errors.length === 0) return null;
  const own = (path: ProblemPath) => path.length === 1 && path[0] === 'state';
  if (!errors.every((each) => own(each.path))) return null;
  return (
    <>
      {errors.map((each) => (
        <BodyText key={each.message}>{each.message}</BodyText>
      ))}
    </>
  );
}

/**
 * Going back to draft after the start is the server's to refuse, so the
 * button stays while live.
 */
export function StatusCard({ org, contest }: { org: string; contest: string }) {
  const settings = useContestSettings(org, contest);
  const admin = usePlaceMay({ kind: 'contest', org, contest }).edit_admin_settings;
  const save = useContestSave({ kind: 'contest', org, contest });
  const { at } = useServerClock();
  const [asking, setAsking] = useState<Ask>(null);
  const { field } = useOpenedField(settings.state === 'ready');

  const setState = async (state: string) => {
    await save.send({ change: (fresh) => writeAt(fresh, ['state'], state) });
    setAsking(null);
  };
  const ownRefusal =
    save.state.stage === 'refused' ? ownRefusals(save.state.error) : null;

  return (
    <StatusBox field={field === 'state' ? 'state' : undefined}>
      <Loaded view={settings} compact>
        {(read) => {
          if (read === null) {
            return <BodyText>The contest’s settings cannot be read.</BodyText>;
          }
          const now = new Date(at);
          const standing = standingOf(dated(read.values), now);
          const checks = checksOf(org, contest, read.opening);
          const blocked = checks.length > 0;
          const actions: ReactNode[] = [];
          if (admin && standing === 'draft') {
            actions.push(
              <FieldBox key="open" name="state">
                <Button
                  disabled={blocked}
                  title={
                    blocked ? checks.map((check) => check.text).join(' ') : undefined
                  }
                  loading={save.busy && asking === null}
                  onClick={() => setAsking('open')}
                >
                  Open the contest
                </Button>
              </FieldBox>,
            );
          }
          if (admin && standing === 'live') {
            actions.push(
              <FieldBox key="draft" name="state">
                <Button variant="secondary" onClick={() => setAsking('draft')}>
                  Back to draft
                </Button>
              </FieldBox>,
            );
          }
          if (admin && standing === 'finished') {
            actions.push(
              <FieldBox key="archive" name="state">
                <Button variant="secondary" onClick={() => setAsking('archive')}>
                  Archive
                </Button>
              </FieldBox>,
            );
          }
          return (
            <>
              <ReadOnlyAt place={{ kind: 'contest', org, contest }} allowed={admin} />
              {standing === 'draft' &&
                (blocked ? (
                  <Checklist label="Before it opens" checks={checks} />
                ) : (
                  <BodyText>Nothing keeps it from opening.</BodyText>
                ))}
              {actions.length > 0 && <Group gap="xs">{actions}</Group>}
              {ownRefusal !== null ? (
                <div className={shared.panel} role="alert">
                  {ownRefusal}
                </div>
              ) : (
                <SaveAnswer
                  save={save}
                  problems={(error) => (
                    <DefinitionErrors
                      errors={definitionErrorsOf(error)}
                      placeOf={contestPlaceOf(org, contest, read.stored)}
                    />
                  )}
                  onReload={save.drop}
                />
              )}
              <ConfirmDialog
                opened={asking === 'open'}
                onClose={() => setAsking(null)}
                title="Open the contest?"
                confirm="Open the contest"
                loading={save.busy}
                onConfirm={() => void setState('published')}
              >
                {openingSentences(read.values, now).map((sentence) => (
                  <BodyText key={sentence}>{sentence}</BodyText>
                ))}
              </ConfirmDialog>
              <ConfirmDialog
                opened={asking === 'draft'}
                onClose={() => setAsking(null)}
                title="Put the contest back to draft?"
                confirm="Back to draft"
                variant="danger"
                loading={save.busy}
                onConfirm={() => void setState('draft')}
              >
                <BodyText>
                  Only its organisers see it until it is opened again: contestants can
                  no longer reach it, and nobody new can register. Those already
                  registered stay registered.
                </BodyText>
                <BodyText tone="secondary">
                  Once the contest starts, it can no longer go back to draft.
                </BodyText>
              </ConfirmDialog>
              <ConfirmDialog
                opened={asking === 'archive'}
                onClose={() => setAsking(null)}
                title="Archive the contest?"
                confirm="Archive"
                variant="danger"
                loading={save.busy}
                onConfirm={() => void setState('archived')}
              >
                <BodyText>
                  Nobody can submit to its tasks any more, though they can still be
                  read. Its contestants and their results stay as they are.
                </BodyText>
                <BodyText tone="secondary">
                  To undo it, open the contest’s Settings page, press Every change, and
                  restore the settings as they were before.
                </BodyText>
              </ConfirmDialog>
            </>
          );
        }}
      </Loaded>
    </StatusBox>
  );
}
