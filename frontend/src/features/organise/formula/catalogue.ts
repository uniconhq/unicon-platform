import type { Catalogue } from '@/api/schema';
import type { Where } from './pieces';

/** What a page that writes formulas says when `GET /blocks` fails. */
export const BLOCKS_UNLOADED =
  'The blocks formulas are made of could not be loaded, so formulas cannot be shown, checked or saved. Reload the page to try again.';

/** The blocks a formula at `where` may use, each with the forms it may be used in there. */
export function blocksIn(catalogue: Catalogue, where: Where): Catalogue['blocks'] {
  return catalogue.blocks
    .map((block) => ({
      ...block,
      forms: block.forms.filter(
        (form) => form.scope === 'both' || form.scope === where,
      ),
    }))
    .filter((block) => block.forms.length > 0);
}
