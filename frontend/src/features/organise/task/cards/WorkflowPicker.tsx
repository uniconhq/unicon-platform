import { useState } from 'react';
import { $api } from '@/api/query';
import type { WorkflowItem } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Stack } from '@/ui/layout';
import { WorkflowSearch } from '../../workflow/WorkflowSearch';
import { parseUse } from '../../workflow/queries';

/** The workflow `ref` names: from those listed, else read on its own. */
function useWorkflowAt(ref: string, items: WorkflowItem[]) {
  const { owner = '', name = '' } = parseUse(ref) ?? {};
  const listed = items.find((each) => each.owner === owner && each.name === name);
  const page = $api.useQuery(
    'get',
    '/api/v1/workflows/{owner}/{name}',
    { params: { path: { owner, name } } },
    { enabled: name !== '' && listed === undefined, retry: false },
  );
  return { item: listed ?? page.data, unread: page.isLoadingError };
}

/** A saved pin remains visible even after its owner stops new use. */
export function WorkflowPicker({
  value,
  items,
  onChange,
  disabled = false,
}: {
  value: string;
  items: WorkflowItem[];
  onChange: (ref: string) => void;
  disabled?: boolean;
}) {
  const [opened, setOpened] = useState(false);
  const { item, unread } = useWorkflowAt(value, items);
  const mark = item?.yanked[parseUse(value)?.version ?? ''];
  return (
    <Stack gap={8} align="flex-start">
      <BodyText>{value || 'No workflow chosen'}</BodyText>
      {item?.description && <BodyText tone="secondary">{item.description}</BodyText>}
      {mark && <BodyText>Not for new tasks. {mark.reason}</BodyText>}
      {unread && <BodyText>This workflow could not be read.</BodyText>}
      <Button variant="secondary" disabled={disabled} onClick={() => setOpened(true)}>
        Choose a workflow
      </Button>
      {opened && (
        <WorkflowSearch
          onClose={() => setOpened(false)}
          onChoose={(ref) => {
            onChange(ref);
            setOpened(false);
          }}
        />
      )}
    </Stack>
  );
}
