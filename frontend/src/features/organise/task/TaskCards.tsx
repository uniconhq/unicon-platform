import { useQuery } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import { BodyText } from '@/ui/BodyText';
import { counted } from '@/lib/counted';
import { useTaskQueue } from '../gradings/queue-depth';
import { Line } from '../shared/Line';
import { announcementsQuery } from '../threads/announcements';
import { publishedLine } from './published';
import { UNPUBLISHED, isUnpublished } from './marking';
import { AnnouncementsLine } from '../threads/AnnouncementsLine';

type TaskPath = { org: string; contest: string; task: string };

const TASK = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}';

export function MarkingCard({ path }: { path: TaskPath }) {
  const view = queryView(
    $api.useQuery('get', `${TASK}/organise/queue`, { params: { path } }),
  );
  if (isUnpublished(view)) return <BodyText>{UNPUBLISHED}</BodyText>;
  return (
    <Line
      view={view}
      say={(rows) => {
        const pending = rows
          .flatMap((row) => row.submissions)
          .filter((submission) =>
            submission.marks.some((mark) => mark.mark === null),
          ).length;
        return pending === 0
          ? 'Nothing is waiting for a mark.'
          : `${counted(pending, 'submission')} waiting for marks`;
      }}
    />
  );
}

export function GradingsCard({ path }: { path: TaskPath }) {
  const view = queryView(useTaskQueue(path));
  return (
    <Line
      view={view}
      say={({ total, queued, dispatched }) => {
        if (total === 0) return 'Nothing has been graded yet.';
        const waiting = queued + dispatched;
        return `${counted(total, 'grading')}, ${waiting === 0 ? 'none' : String(waiting)} waiting to be graded.`;
      }}
    />
  );
}

export function PublicationsCard({ path }: { path: TaskPath }) {
  const view = queryView($api.useQuery('get', TASK, { params: { path } }));
  return <Line view={view} say={(state) => publishedLine(state.latest)} />;
}

export function AnnouncementsCard({ path }: { path: TaskPath }) {
  return (
    <AnnouncementsLine
      view={queryView(useQuery(announcementsQuery({ kind: 'task', ...path })))}
    />
  );
}
