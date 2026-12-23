import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import type { FileChange } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { CodeEditor } from '@/ui/CodeEditor';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { formatDateTime } from '@/lib/time';
import { fileQuery, type ContestPlace } from '../../shared/place';
import { RestoreVersion } from './RestoreVersion';
import { shortVersion } from './short-version';
import shared from '../../shared/organise.module.css';

/**
 * Whether or not they still hold a role. One whose account Forgejo no
 * longer knows shows its number, and one it could not match to an account
 * says so.
 */
function authorName(change: FileChange): string {
  if (change.author !== null) return change.author;
  if (change.author_id === null) return 'an unknown author';
  return `account ${String(change.author_id)}`;
}

function Made({ change, now }: { change: FileChange; now: string | null }) {
  return (
    <BodyText tone="secondary">
      {authorName(change)} · {formatDateTime(change.at)}
      {now !== null && ` · ${now}`}
    </BodyText>
  );
}

export function ContestChanges({
  place,
  manages,
}: {
  place: ContestPlace;
  manages: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [viewing, setViewing] = useState<string | null>(null);
  const history = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/history',
      {
        params: {
          path: { org: place.org, contest: place.contest },
          query: { path: 'contest.yaml' },
        },
      },
      { enabled: open },
    ),
  );
  return (
    <>
      <Group gap="xs">
        <Button size="xs" variant="secondary" onClick={() => setOpen(!open)}>
          {open ? 'Hide the changes' : 'Every change'}
        </Button>
      </Group>
      {open && (
        <Loaded view={history} rows={3}>
          {(changes) => (
            <ol className={shared.list} aria-label="Changes to the settings">
              {changes.map((change, at) => (
                <li key={change.version}>
                  <BodyText>{change.message}</BodyText>
                  <Made change={change} now={at === 0 ? 'as they are now' : null} />
                  {at > 0 && (
                    <Group gap="xs">
                      <Button
                        size="xs"
                        variant="secondary"
                        label={`Read the settings as they were on ${formatDateTime(change.at)}`}
                        onClick={() =>
                          setViewing(viewing === change.version ? null : change.version)
                        }
                      >
                        {viewing === change.version ? 'Close' : 'Read'}
                      </Button>
                    </Group>
                  )}
                  {at > 0 && manages && (
                    <RestoreVersion
                      place={place}
                      version={change.version}
                      label={`Restore the settings as they were on ${formatDateTime(change.at)}`}
                    />
                  )}
                  {viewing === change.version && (
                    <OldSettings place={place} version={change.version} />
                  )}
                </li>
              ))}
            </ol>
          )}
        </Loaded>
      )}
    </>
  );
}

function OldSettings({ place, version }: { place: ContestPlace; version: string }) {
  const view = queryView(
    useQuery({
      ...fileQuery(place, 'contest.yaml', version),
      // A version never changes, so once read it is never read again.
      staleTime: Infinity,
    }),
  );
  return (
    <Loaded view={view} rows={4}>
      {(file) => (
        <CodeEditor
          label={`The settings as they were on ${shortVersion(version)}`}
          value={file.content}
          language="yaml"
          rows={12}
          readOnly
        />
      )}
    </Loaded>
  );
}
