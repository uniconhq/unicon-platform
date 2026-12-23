import { Button } from '@/ui/Button';
import type { TaskPlace } from '../shared/place';
import { useTaskSave } from './use-task-save';
import { TaskSaveAnswer } from './TaskSaveAnswer';

/**
 * "Restore this version" of a task: the task as it was at `version`, saved
 * again as a new save through the task's one save, and answered as any
 * other, below the button.
 */
export function RestoreTask({
  place,
  version,
  label,
}: {
  place: TaskPlace;
  version: string;
  label: string;
}) {
  const saving = useTaskSave(place);
  return (
    <>
      <Button
        size="xs"
        variant="secondary"
        label={label}
        loading={saving.busy}
        onClick={() => saving.restore(version)}
      >
        Restore this version
      </Button>
      <TaskSaveAnswer saving={saving} onDiscard={saving.drop} />
    </>
  );
}
