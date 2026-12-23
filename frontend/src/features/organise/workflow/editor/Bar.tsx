import type { ReactNode } from 'react';
import { useNavigate } from 'react-router';
import type { WorkflowItem } from '@/api/schema';
import { Select } from '@/ui/Select';
import { Group } from '@/ui/layout';
import { workflowPath } from '@/lib/organiser-paths';
import { latestVersion, versionNumber } from '../versions';
import classes from './editor.module.css';
import shared from '../workflow.module.css';

const DRAFT = '';

/** The versions newest first: by number, any other name after them as listed. */
function newestFirst(versions: readonly string[]): string[] {
  const numbered = versions
    .filter((version) => versionNumber(version) !== null)
    .sort((a, b) => (versionNumber(b) ?? 0) - (versionNumber(a) ?? 0));
  return [
    ...numbered,
    ...versions.filter((version) => versionNumber(version) === null),
  ];
}

/**
 * It stays in view as the page scrolls down a tall graph; the switcher's name
 * is for a screen reader, its value saying what is shown. The sentence under
 * it scrolls away with the page.
 */
export function WorkflowBar({
  page,
  version,
  status,
  tools,
  children,
}: {
  page: WorkflowItem;
  /** Null for the draft. */
  version: string | null;
  /** A short line after the switcher, such as whether the draft is saved. */
  status?: ReactNode;
  tools?: ReactNode;
  children: ReactNode;
}) {
  const navigate = useNavigate();
  const latest = latestVersion(page.versions);
  const options = [
    ...(page.editable ? [{ value: DRAFT, label: 'The draft' }] : []),
    ...newestFirst(page.versions).map((each) => ({
      value: each,
      label: `${each === latest ? `${each}, the latest version` : `Version ${each}`}${page.yanked[each] ? ' · Not for new tasks' : ''}`,
    })),
  ];
  return (
    <>
      <div className={classes.barFrame} data-workflow-bar>
        <Group gap="8px 16px" role="toolbar" aria-label="The workflow">
          {options.length > 0 && (
            <div className={classes.switch}>
              <Select
                label="Showing"
                labelHidden
                value={version ?? DRAFT}
                options={options}
                onChange={(chosen) =>
                  void navigate(
                    workflowPath(
                      page.owner,
                      page.name,
                      chosen === DRAFT ? undefined : chosen,
                    ),
                  )
                }
              />
            </div>
          )}
          {status !== undefined && <div>{status}</div>}
          {tools !== undefined && (
            <Group gap={8} role="group" aria-label="Editing">
              {tools}
            </Group>
          )}
          <div className={shared.barActions}>{children}</div>
        </Group>
      </div>
      {version !== null && page.yanked[version] && (
        <p className={classes.where}>
          Not for new tasks. {page.yanked[version].reason}
        </p>
      )}
      <p className={classes.where}>
        {version === null
          ? 'You are editing the draft. Publishing freezes it as saved, as a version tasks can choose.'
          : `You are looking at ${version}, a version. It never changes; tasks that chose it grade with it.`}
      </p>
    </>
  );
}
