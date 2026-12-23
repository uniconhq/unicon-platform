import { useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router';
import { $api, queryView } from '@/api/query';
import { toApiError, type ApiError } from '@/api/problem';
import type { Primitive, WorkflowItem as Workflow } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { Page, PageHeader } from '@/ui/Page';
import { PageLink } from '@/ui/PageLink';
import { SectionTitle } from '@/ui/SectionTitle';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { PageSkeleton } from '@/ui/feedback/PageSkeleton';
import { WORKFLOWS_PATH } from '@/lib/organiser-paths';
import { useWorkflowParams } from '@/lib/route-params';
import { DefinitionErrors } from '../shared/DefinitionErrors';
import type { Values } from '../shared/values';
import { WorkflowBar } from './editor/Bar';
import { checkQuery } from './draft/check';
import { draftQuery } from './draft/draft-query';
import { Editor } from './editor/Editor';
import { VersionGraph } from './version/VersionGraph';
import { StopNewUse } from './version/StopNewUse';
import { latestVersion } from './versions';
import { usePrimitives, useWorkflowVersion } from './queries';
import classes from './workflow.module.css';

/**
 * For someone who may edit it, the editor over its draft; for anyone else,
 * and for any version asked for by `?version=`, the version drawn the same
 * way, read-only, with a copy into a workflow of one's own.
 */
export function WorkflowPage() {
  const { owner, name } = useWorkflowParams();
  const [search] = useSearchParams();
  const asked = search.get('version');
  const page = queryView(
    $api.useQuery('get', '/api/v1/workflows/{owner}/{name}', {
      params: { path: { owner, name } },
    }),
  );
  const primitives = queryView(usePrimitives());

  return (
    <Page>
      <PageHeader
        title={`${owner}/${name}`}
        meta={
          page.state === 'ready' ? (
            <>
              <BodyText size="sm" tone="secondary">
                {page.data.versions.length === 0
                  ? 'No version yet'
                  : page.data.versions.length === 1
                    ? 'One version'
                    : `${String(page.data.versions.length)} versions`}
              </BodyText>
            </>
          ) : undefined
        }
        links={<PageLink to={WORKFLOWS_PATH}>All workflows</PageLink>}
      />
      {(page.state === 'loading' || primitives.state === 'loading') && (
        <PageSkeleton rows={6} />
      )}
      {page.state === 'error' && <ErrorBlock error={page.error} onRetry={page.retry} />}
      {primitives.state === 'error' && (
        <ErrorBlock error={primitives.error} onRetry={primitives.retry} />
      )}
      {page.state === 'ready' && primitives.state === 'ready' && (
        <Shown page={page.data} primitives={primitives.data} asked={asked} />
      )}
    </Page>
  );
}

function Shown({
  page,
  primitives,
  asked,
}: {
  page: Workflow;
  primitives: Primitive[];
  asked: string | null;
}) {
  if (page.editable && asked === null)
    return <DraftView page={page} primitives={primitives} />;
  return (
    <VersionView
      page={page}
      primitives={primitives}
      version={asked ?? latestVersion(page.versions) ?? null}
    />
  );
}

function DraftView({ page, primitives }: { page: Workflow; primitives: Primitive[] }) {
  const query = useQuery(draftQuery(page.owner, page.name));
  // Each reload starts the editor again on the draft as read.
  const [reloads, setReloads] = useState(0);
  const [failed, setFailed] = useState<ApiError | null>(null);
  const reload = async () => {
    setFailed(null);
    const { isSuccess, error } = await query.refetch();
    if (isSuccess) setReloads((count) => count + 1);
    else setFailed(toApiError(error));
  };
  return (
    <Loaded view={queryView(query)} rows={6}>
      {(draft) => (
        <>
          {failed !== null && (
            <ErrorBlock
              error={failed}
              alert
              heading="Couldn’t reload"
              onRetry={() => void reload()}
            />
          )}
          <Editor
            key={reloads}
            page={page}
            draft={draft}
            primitives={primitives}
            onReload={() => void reload()}
          />
        </>
      )}
    </Loaded>
  );
}

function VersionView({
  page,
  primitives,
  version,
}: {
  page: Workflow;
  primitives: Primitive[];
  version: string | null;
}) {
  const { owner, name } = page;
  const read = queryView(
    useWorkflowVersion(version === null ? null : { owner, name, version }),
  );
  const request = read.state === 'ready' ? read.data.request : null;
  const checked = useQuery({ ...checkQuery(request ?? {}), enabled: request !== null });
  if (version === null)
    return (
      <BodyText>
        This workflow has no version yet, so there is nothing of it to show you.
      </BodyText>
    );
  const ref = `${owner}/${name}@${version}`;
  const bar = (actions: ReactNode) => (
    <WorkflowBar page={page} version={version}>
      {actions}
    </WorkflowBar>
  );
  if (read.state === 'loading') return <PageSkeleton rows={6} />;
  if (read.state === 'error')
    return (
      <>
        {bar(null)}
        <Unopenable
          label={ref}
          // A version that is not there will not be there on asking again.
          onRetry={read.error.code === 'not_found' ? undefined : read.retry}
        >
          <BodyText>{read.error.detail ?? read.error.message}</BodyText>
        </Unopenable>
      </>
    );
  if (checked.isPending) return <PageSkeleton rows={6} />;
  if (checked.isError)
    return (
      <ErrorBlock
        error={toApiError(checked.error)}
        onRetry={() => void checked.refetch()}
      />
    );
  if (checked.data.problems.length > 0)
    return (
      <>
        {bar(null)}
        <Unopenable label={ref}>
          <DefinitionErrors errors={checked.data.problems} />
        </Unopenable>
      </>
    );
  return (
    <Drawn
      page={page}
      version={version}
      request={read.data.request}
      primitives={primitives}
    />
  );
}

/**
 * A version the server refused to serve, or its check refuses. A version
 * passed every check when it was made and never changes, so one the check
 * refuses now is one nothing can use; its owner publishes a new version.
 */
function Unopenable({
  label,
  onRetry,
  children,
}: {
  label: string;
  onRetry?: () => void;
  children: ReactNode;
}) {
  return (
    <Card>
      <div className={classes.stack} role="alert">
        <SectionTitle>{label}</SectionTitle>
        <BodyText>This version cannot be opened, because:</BodyText>
        {children}
        {onRetry !== undefined && (
          <div>
            <Button variant="secondary" onClick={onRetry}>
              Try again
            </Button>
          </div>
        )}
      </div>
    </Card>
  );
}

function Drawn({
  page,
  version,
  request,
  primitives,
}: {
  page: Workflow;
  version: string;
  request: Values;
  primitives: Primitive[];
}) {
  return (
    <VersionGraph
      owner={page.owner}
      name={page.name}
      version={version}
      request={request}
      primitives={primitives}
      bar={(tools) => (
        <>
          <WorkflowBar page={page} version={version} tools={tools}>
            {page.editable && (
              <StopNewUse key={version} page={page} version={version} />
            )}
          </WorkflowBar>
          <SectionTitle>{`${page.owner}/${page.name}@${version}`}</SectionTitle>
        </>
      )}
    />
  );
}
