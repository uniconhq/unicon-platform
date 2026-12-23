import { useQuery } from '@tanstack/react-query';
import { ListedVersionFile, SavedFolder } from '../../shared/FilePreview';
import type { VersionPlace } from '../../shared/place';
import type { Values } from '../../shared/values';
import type { Catalogue } from '../catalogue';
import { checkQuery } from '../draft/check';
import { NO_PINS } from '../draft/pins';
import type { Workflow } from '../model';
import { Drawer } from '../panels/Drawer';
import { LockedPanel } from '../panels/fields';
import { PanelFor } from '../panels/PanelFor';
import { drawerTitle, type Selected } from '../selection';
import { fileType } from '../words';

const NOTHING = () => undefined;

/** The file or folder of the version selected, to look at or download. */
function VersionFiles({
  place,
  selected,
}: {
  place: VersionPlace;
  selected: Selected;
}) {
  if (selected.kind === 'files')
    return (
      <SavedFolder
        place={place}
        path=""
        title="Files"
        heading={`The files of ${place.version}`}
      />
    );
  if (selected.kind !== 'file') return null;
  const { path } = selected;
  return fileType(path) === 'folder' ? (
    <SavedFolder key={path} place={place} path={path.replace(/\/$/, '')} />
  ) : (
    <ListedVersionFile key={path} place={place} path={path} />
  );
}

/**
 * The editor's drawer with the fields locked, as a version never changes. A
 * version passed every check when it was published, so it has no problems to
 * show.
 */
export function VersionDrawer({
  owner,
  name,
  version,
  request,
  workflow,
  catalogue,
  selected,
  onClose,
}: {
  owner: string;
  name: string;
  version: string;
  request: Values;
  workflow: Workflow;
  catalogue: Catalogue;
  selected: Selected | null;
  onClose: () => void;
}) {
  const checked = useQuery({
    ...checkQuery(request),
    enabled: selected?.kind === 'link',
  });
  return (
    <Drawer title={drawerTitle(selected, workflow)} onClose={onClose}>
      {selected !== null && selected.kind !== 'files' && (
        <LockedPanel>
          <PanelFor
            selected={selected}
            workflow={workflow}
            catalogue={catalogue}
            pins={NO_PINS}
            pipes={checked.data?.pipes ?? []}
            fitting={() => []}
            reading={false}
            files={[]}
            listed={false}
            staging={{
              place: { kind: 'workflow', owner, name },
              changes: [],
              onChange: NOTHING,
              onBusy: NOTHING,
              onLost: NOTHING,
              disabled: true,
            }}
            change={NOTHING}
            select={NOTHING}
            onOpenBox={NOTHING}
          />
        </LockedPanel>
      )}
      {/* Outside the locked panel, whose fields are disabled, so a folder opens. */}
      {selected !== null && (
        <VersionFiles
          place={{ kind: 'version', owner, name, version }}
          selected={selected}
        />
      )}
    </Drawer>
  );
}
