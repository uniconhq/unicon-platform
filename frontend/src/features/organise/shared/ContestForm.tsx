import type { ReactNode } from 'react';
import { queryView } from '@/api/query';
import type { DefinitionError, Option, Settings } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Loaded } from '@/ui/feedback/Loaded';
import { PageSkeleton } from '@/ui/feedback/PageSkeleton';
import { PageLink } from '@/ui/PageLink';
import { useFocusKept } from '@/lib/use-focus-kept';
import { viewFilePath } from './contest-places';
import { DefinitionErrors } from './DefinitionErrors';
import { usePlaceMayRead } from './may';
import { contestPlaceOf } from './opened-field';
import { settingsQuery } from './place';
import { definitionErrorsOf } from './refusals';
import { Notes, SaveAnswer } from './SaveAnswer';
import { useContestSave, withChange } from './use-contest-save';
import { useOwnRead } from './use-own-read';
import type { Values } from './values';
import classes from './forms.module.css';

/**
 * What a form is handed: the settings as read, the way to save a change to
 * them, and what the last save was refused for, each at its path in the
 * file, so a form can say it on the field that caused it.
 */
export type ContestFormProps = {
  /** Whether the organiser may change the admin's settings. */
  admin: boolean;
  values: Values;
  /** Where the contest's gradings may run, as the server offers them, and where they run now. */
  machines: Option[];
  pool: string;
  /** Each leaderboard column's line, as the server prints it, by its leaderboard's key and its name. */
  formulas: Settings['formulas'];
  /** What the contest's entry is where its settings say nothing, as the server says. */
  defaults: Settings['defaults'];
  busy: boolean;
  /** Whether the last save asks before it publishes. */
  asking: boolean;
  saved: boolean;
  /** Apply the form's changes to a copy of the values as read and save them. */
  onSave: (change: (values: Values) => void) => void;
  refused: DefinitionError[];
};

/**
 * A contest's settings as a form, read afresh as it opens. Saving sends every
 * value with the token they were read at; the server writes them into the
 * file. Settings that do not read are no form: it says why, and where an
 * admin fixes them as text.
 */
export function ContestForm({
  org,
  contest,
  children,
}: {
  org: string;
  contest: string;
  children: (props: ContestFormProps) => ReactNode;
}) {
  const place = { kind: 'contest' as const, org, contest };
  const may = usePlaceMayRead(place);
  const query = useOwnRead(settingsQuery(place));
  const save = useContestSave(place);
  const { state } = save;
  // A save's read replaces what is typed, and its question is about the values sent.
  const locked = save.busy || state.stage === 'asking';
  const keepFocus = useFocusKept(locked);
  // A form opened by a link focuses its field once, so it waits to be editable.
  if (may === undefined) return <PageSkeleton rows={6} />;

  return (
    <Loaded view={queryView(query)} rows={6}>
      {(settings) => {
        const { values, token, machines, pool, formulas, defaults } = settings;
        return (
          <div>
            {values === null ? (
              <div role="alert">
                <BodyText>
                  These settings cannot be read, so they cannot be changed here.
                </BodyText>
                {settings.unreadable !== null && (
                  <BodyText tone="secondary">{settings.unreadable}</BodyText>
                )}
                <BodyText tone="secondary">
                  Fix them as text in{' '}
                  <PageLink to={viewFilePath(org, contest)}>
                    the stored settings
                  </PageLink>
                  .
                </BodyText>
              </div>
            ) : (
              <fieldset
                key={token ?? ''}
                disabled={locked}
                onFocus={keepFocus}
                role="presentation"
                className={classes.held}
              >
                {children({
                  admin: may.edit_admin_settings,
                  values,
                  machines,
                  pool,
                  formulas,
                  defaults,
                  busy: save.busy,
                  asking: state.stage === 'asking',
                  saved: state.stage === 'saved',
                  refused:
                    state.stage === 'refused' ? definitionErrorsOf(state.error) : [],
                  onSave: (change) =>
                    void save.send({ change, read: { values, token } }),
                })}
              </fieldset>
            )}
            <SaveAnswer
              save={save}
              saved={({ notes, kept }) => (
                <>
                  <BodyText>Saved.</BodyText>
                  {kept && (
                    <BodyText>
                      Someone else changed other settings of this contest since you
                      opened them. Their changes are kept too.
                    </BodyText>
                  )}
                  <Notes label="About the leaderboards:" notes={notes} />
                </>
              )}
              problems={(error, sent) => (
                <DefinitionErrors
                  errors={definitionErrorsOf(error)}
                  placeOf={contestPlaceOf(org, contest, withChange(values ?? {}, sent))}
                />
              )}
              onReload={() => {
                save.drop();
                void query.refetch();
              }}
            />
          </div>
        );
      }}
    </Loaded>
  );
}
