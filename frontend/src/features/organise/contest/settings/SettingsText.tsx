import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { $api } from '@/api/query';
import { toApiError } from '@/api/problem';
import type { DefinitionError, FileContent, Settings } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { CodeEditor } from '@/ui/CodeEditor';
import { PageLink } from '@/ui/PageLink';
import { contestPath } from '@/lib/organiser-paths';
import { contestSectionPath } from '@/lib/sections';
import { DefinitionErrors } from '../../shared/DefinitionErrors';
import { contestPlaceOf } from '../../shared/opened-field';
import { readContest } from '../../shared/contest-values';
import { definitionErrorsOf } from '../../shared/refusals';
import { ContestChanges } from './ContestChanges';
import { settingsQuery, type ContestPlace } from '../../shared/place';
import shared from '../../shared/organise.module.css';

/**
 * The contest's settings file, `contest.yaml`: changed only on the contest's
 * pages, and shown here to read. When it does not read, so those pages cannot
 * change it, the page offers its managers the text.
 */

/**
 * Null when the settings read. Settings the server refuses as they are do not
 * read either, since no save of its pages could get past them.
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
      <PageLink to={contestSectionPath(org, contest, 'leaderboards')}>
        Leaderboards
      </PageLink>
      , and the rest in the form above.
    </BodyText>
  );
}

export function SettingsText({
  place,
  file,
  manages,
  editor,
}: {
  place: ContestPlace;
  file: FileContent;
  manages: boolean;
  /** For a manager while the settings cannot be read. */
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
