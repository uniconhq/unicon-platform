import { $api, queryView } from '@/api/query';
import type { Announcement } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Card } from '@/ui/Card';
import { SectionTitle } from '@/ui/SectionTitle';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { announcementAnchor } from '@/ui/threads/anchors';
import { AnnouncementContent } from '@/ui/threads/ThreadParts';
import { itemClass } from '@/ui/threads/item-class';
import classes from '@/ui/threads/threads.module.css';
import { Stack } from '@/ui/layout';

function AnnouncementItem({
  announcement,
  showPlace,
}: {
  announcement: Announcement;
  showPlace: boolean;
}) {
  return (
    <li
      className={itemClass(announcement)}
      id={announcementAnchor({
        task: announcement.where.task,
        number: announcement.number,
      })}
    >
      <AnnouncementContent announcement={announcement} showPlace={showPlace} />
    </li>
  );
}

function Listed({
  announcements,
  showPlace,
}: {
  announcements: Announcement[];
  showPlace: boolean;
}) {
  if (announcements.length === 0) {
    return <BodyText tone="secondary">There are no announcements yet.</BodyText>;
  }
  return (
    <ol className={classes.list} aria-label="Announcements">
      {[...announcements].reverse().map((announcement) => (
        <AnnouncementItem
          key={`${announcement.where.task ?? ''}#${String(announcement.number)}`}
          announcement={announcement}
          showPlace={showPlace}
        />
      ))}
    </ol>
  );
}

/** Refetched when a nudge says one changed, and every minute whatever the live stream does. */
export function ContestAnnouncements({
  org,
  contest,
}: {
  org: string;
  contest: string;
}) {
  const view = queryView(
    $api.useQuery('get', '/api/v1/orgs/{org}/contests/{contest}/home/announcements', {
      params: { path: { org, contest } },
    }),
  );
  return (
    <Stack gap="sm">
      <SectionTitle>Announcements</SectionTitle>
      <Loaded view={view} rows={2}>
        {(announcements) => <Listed announcements={announcements} showPlace />}
      </Loaded>
    </Stack>
  );
}

export function TaskAnnouncements({
  org,
  contest,
  task,
}: {
  org: string;
  contest: string;
  task: string;
}) {
  const view = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/page/announcements',
      { params: { path: { org, contest, task } } },
    ),
  );
  if (view.state === 'loading') return null;
  if (view.state === 'ready' && view.data.length === 0) return null;
  return (
    <Card>
      <Stack gap="sm">
        <SectionTitle>Announcements</SectionTitle>
        {view.state === 'error' && (
          <ErrorBlock error={view.error} onRetry={view.retry} />
        )}
        {view.state === 'ready' && (
          <Listed announcements={view.data} showPlace={false} />
        )}
      </Stack>
    </Card>
  );
}
