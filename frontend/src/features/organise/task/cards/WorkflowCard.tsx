import { queryView } from '@/api/query';
import type { WorkflowForm } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Chip } from '@/ui/Chip';
import { PageLink } from '@/ui/PageLink';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { workflowPath } from '@/lib/organiser-paths';
import { FieldBox } from '../../shared/FieldBox';
import { VersionGraph } from '../../workflow/version/VersionGraph';
import { BuildCard } from '../BuildCard';
import { WorkflowPicker } from './WorkflowPicker';
import {
  parseUse,
  usePrimitives,
  useWorkflowList,
  useWorkflowVersion,
} from '../../workflow/queries';

/** The workflow named, as the chip shows it, linking to its page at that version. */
function WorkflowChip({ workflow }: { workflow: string }) {
  const parts = parseUse(workflow);
  if (parts === null) return <Chip>{workflow}</Chip>;
  return (
    <PageLink
      to={workflowPath(parts.owner, parts.name, parts.version)}
      label={`Open ${workflow}`}
    >
      <Chip>{workflow}</Chip>
    </PageLink>
  );
}

/**
 * The steps of the chosen version, drawn read-only as its own page draws
 * them: a box clicked opens with its drawer, Files lists the version's
 * files, and the switch shows the inputs and files the steps read.
 */
function Steps({ workflow }: { workflow: string }) {
  const parts = parseUse(workflow);
  const version = queryView(useWorkflowVersion(parts));
  const primitives = queryView(usePrimitives());
  if (version.state === 'error') {
    return (
      <BodyText tone="secondary">
        Its steps cannot be shown: {version.error.detail ?? version.error.title}
      </BodyText>
    );
  }
  if (parts === null) return null;
  return (
    <Loaded view={version} rows={4}>
      {(read) => (
        <Loaded view={primitives} rows={4}>
          {(list) => (
            <VersionGraph
              {...parts}
              request={read.request}
              primitives={list}
              bar={(tools) => <Group gap="xs">{tools}</Group>}
            />
          )}
        </Loaded>
      )}
    </Loaded>
  );
}

/** That the saved workflow has a newer version, to take with one click. */
function NewerVersion({
  form,
  chosen,
  onTake,
}: {
  form: WorkflowForm | null;
  chosen: string;
  /** Null for who may not. */
  onTake: ((ref: string) => void) | null;
}) {
  const parts = parseUse(form?.workflow ?? '');
  if (parts === null || !form?.newer) return null;
  const newer = `${parts.owner}/${parts.name}@${form.newer}`;
  return (
    <Group gap="xs" role="status" aria-label="A newer version">
      <Chip tone="warn">{form.newer} available</Chip>
      <BodyText tone="secondary">
        The task grades with {form.workflow} until {newer} is chosen and saved.
      </BodyText>
      {chosen !== newer && onTake !== null && (
        <Button size="xs" variant="secondary" onClick={() => onTake(newer)}>
          Use {form.newer}
        </Button>
      )}
    </Group>
  );
}

/**
 * The Workflow card: which workflow grades the task, as a chip that opens its
 * page; a newer version when there is one, to take with one click; the
 * picker of workflows and versions; and the chosen version's steps, drawn.
 * Choosing here changes the task's other cards to the chosen workflow's
 * inputs at once, and is saved with them, by the one save bar.
 */
export function WorkflowCard({
  form,
  value,
  onChange,
  disabled,
}: {
  /** What the backend says of the saved workflow, null when it could not. */
  form: WorkflowForm | null;
  value: string;
  onChange: (ref: string) => void;
  disabled: boolean;
}) {
  const saved = form?.workflow ?? null;
  const list = queryView(useWorkflowList());
  const chosen = value.trim();
  return (
    <BuildCard
      id="workflow"
      title="Workflow"
      line="How every submission is graded."
      aside={saved !== null ? <WorkflowChip workflow={saved} /> : undefined}
    >
      {saved === null && chosen === '' && (
        <BodyText>
          No workflow is chosen yet. Choose one to say how the task grades.
        </BodyText>
      )}
      {form?.problem && <BodyText>{form.problem}</BodyText>}
      {form?.yanked && <BodyText>Not for new tasks. {form.yanked.reason}</BodyText>}
      <NewerVersion form={form} chosen={chosen} onTake={disabled ? null : onChange} />
      <FieldBox name="workflow">
        <Loaded view={list} rows={1}>
          {(items) => (
            <WorkflowPicker
              value={chosen}
              items={items}
              onChange={onChange}
              disabled={disabled}
            />
          )}
        </Loaded>
      </FieldBox>
      {saved !== null && chosen !== saved && chosen !== '' && (
        <BodyText tone="secondary">
          Saving changes the task from {saved} to {chosen}. The other cards show what{' '}
          {chosen} asks for.
        </BodyText>
      )}
      {parseUse(chosen) !== null && <Steps workflow={chosen} />}
    </BuildCard>
  );
}
