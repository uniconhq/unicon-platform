import { $api } from '@/api/query';
import { GradingsList } from '../gradings/GradingsList';
import { usePlaceMay } from '../shared/may';
import { Stack } from '@/ui/layout';
import { IN_PAGES } from '../gradings/pages';
import { useTaskQueue } from '../gradings/queue-depth';

type TaskPath = { org: string; contest: string; task: string };

/**
 * The task's gradings, newest first, as the contest's feed shows them
 * narrowed to the task, read from the task's own route: who made each
 * submission, where its attempts stand, what they came to and why one
 * failed. A manager of the task gets the same actions as on the feed,
 * and Rejudge for the whole task.
 */
export function GradingsSection({ path }: { path: TaskPath }) {
  const may = usePlaceMay({ kind: 'task', ...path });
  const gradings = $api.useInfiniteQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/gradings',
    { params: { path } },
    IN_PAGES,
  );
  const total = useTaskQueue(path).data?.total;
  return (
    <Stack gap="sm">
      <GradingsList
        path={path}
        gradings={gradings}
        total={total}
        showTask={false}
        rejudge={may.manage ? { task: path.task, button: 'Rejudge' } : null}
        empty="Nothing has been graded yet."
      />
    </Stack>
  );
}
