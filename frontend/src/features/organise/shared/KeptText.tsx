import { Button } from '@/ui/Button';
import { CodeEditor, type CodeLanguage } from '@/ui/CodeEditor';
import { Group } from '@/ui/layout';
import shared from './organise.module.css';

/**
 * The organiser's own text from a save someone else's beat, kept read-only
 * beside their version once the organiser goes on from it, to copy from.
 */
export function KeptText({
  text,
  language,
  onDone,
}: {
  text: string;
  language: CodeLanguage;
  onDone: () => void;
}) {
  return (
    <div className={shared.stack}>
      <CodeEditor
        label="Your text from before, to copy from"
        value={text}
        language={language}
        rows={10}
        readOnly
      />
      <Group gap="xs">
        <Button size="xs" variant="secondary" onClick={onDone}>
          Done with it
        </Button>
      </Group>
    </div>
  );
}
