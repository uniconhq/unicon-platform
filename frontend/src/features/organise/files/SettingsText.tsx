import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { $api } from '@/api/query';
import { toApiError } from '@/api/problem';
import type { DefinitionError, FileContent, Settings } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { CodeEditor } from '@/ui/CodeEditor';
import { PageLink } from '@/ui/PageLink';
import { contestPath } from '@/lib/organiser-paths';
import { contestSectionPath } from '@/lib/sections';
import { DefinitionErrors } from '../DefinitionErrors';
import { contestPlaceOf } from '../contest/opened';
import { readContest } from '../forms/contest-values';
import { definitionErrorsOf } from './refusals';
import { ContestChanges } from './ContestChanges';
import { settingsQuery, type ContestPlace } from './place';
import shared from '../organise.module.css';

/**
 * The contest's settings file, `contest.yaml`: changed only on the contest's
 * pages, and shown here to read and check, with every change to it. When it
 * does not read, so those pages cannot change it, the page says why and
 * offers its managers the text, with each problem named; the pages come back
 * once it reads.
 */

/**
 * Why the settings do not read, and the problems the forge names in them,
 * or null when they read. Settings that are not a list of settings do not
 * read; nor do ones holding a key in a shape the pages cannot read, nor ones
 * the forge refuses as they are, which no save of its pages could get past.
 */
function useUnread(
  place: ContestPlace,
  file: FileContent,
  settings: Settings | undefined,
): { reason: string | null; problems: DefinitionError[] } | null {
  const standings = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/organise/tasks',
    { params: { path: { org: place.org, contest: place.contest } } },
    { retry: false },
  );
  if (file.encoding !== 'utf-8')
    return { reason: 'The file is not text.', problems: [] };
  const reason =
    settings === undefined
      ? null
      : settings.values === null
        ? (settings.unreadable ?? 'The file does not hold a list of settings.')
        : unreadReason(readContest(settings.values).unreadable);
  const refused =
    standings.isError && toApiError(standings.error).code === 'invalid_definition'
      ? definitionErrorsOf(toApiError(standings.error))
      : [];
  return reason === null && refused.length === 0 ? null : { reason, problems: refused };
}

function unreadReason(unreadable: string[]): string | null {
  return unreadable.length === 0
    ? null
    : `The pages cannot read ${unreadable.join(', ')}.`;
}

/**
 * Where the settings are changed, as links to the pages that change them.
 * The settings are read on the page whose form changes the rest of them, so
 * that form is the one above, not a link to the page itself.
 */
function WhereChanged({ place }: { place: ContestPlace }) {
  const { org, contest } = place;
  return (
    <BodyText>
      The contest’s settings as they are stored, for reading only. They are changed on
      the contest’s pages: its{' '}
      <PageLink to={contestPath(org, contest)}>status and tasks</PageLink>,{' '}
      <PageLink to={contestSectionPath(org, contest, 'entry')}>
        How people enter
      </PageLink>{' '}
      and{' '}
      <PageLink to={contestSectionPath(org, contest, 'boards')}>Leaderboards</PageLink>,
      and the rest in the form above.
    </BodyText>
  );
}

/**
 * The settings file, to read, with where it is changed and every change to
 * it; or, when it does not read, why, with its problems, and for a manager
 * `editor`, the text to mend it in.
 */
export function SettingsText({
  place,
  file,
  manages,
  editor,
}: {
  place: ContestPlace;
  file: FileContent;
  manages: boolean;
  /** The settings as text to edit and save, for a manager while they do not read. */
  editor: ReactNode;
}) {
  const settings = useQuery(settingsQuery(place));
  const unread = useUnread(place, file, settings.data);
  const placeOf = contestPlaceOf(
    place.org,
    place.contest,
    settings.data?.values ?? undefined,
  );
  return (
    <div className={shared.stack}>
      {unread === null ? (
        <WhereChanged place={place} />
      ) : (
        <div className={shared.panel} role="alert">
          <BodyText>
            These settings cannot be read, so the pages cannot change them.
          </BodyText>
          {unread.reason !== null && (
            <BodyText tone="secondary">{unread.reason}</BodyText>
          )}
          <DefinitionErrors errors={unread.problems} placeOf={placeOf} />
          <BodyText tone="secondary">
            {manages
              ? 'Fix them here as text. The pages work again once the settings can be read.'
              : 'See who can on the organisers page.'}
          </BodyText>
        </div>
      )}
      {unread !== null && manages ? (
        editor
      ) : (
        <CodeEditor
          label="The contest’s settings"
          value={file.content}
          language="yaml"
          rows={18}
          readOnly
        />
      )}
      <ContestChanges place={place} manages={manages} />
    </div>
  );
}
