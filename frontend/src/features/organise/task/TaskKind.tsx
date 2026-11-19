import { queryView } from '@/api/query';
import { Loaded } from '@/ui/feedback/Loaded';
import { useWorkflowList } from './build-data';
import type { Kind } from './new-task';
import { WorkflowPicker } from './WorkflowPicker';

/**
 * The workflow a new task runs. The task is created naming none, then its
 * first save names the one chosen here.
 */
export function TaskKind({
  value,
  onChange,
}: {
  value: Kind;
  onChange: (kind: Kind) => void;
}) {
  const list = queryView(useWorkflowList());
  return (
    <Loaded view={list} rows={3}>
      {(items) => (
        <WorkflowPicker
          value={value.workflow}
          items={items}
          onChange={(workflow) => onChange({ workflow })}
        />
      )}
    </Loaded>
  );
}
