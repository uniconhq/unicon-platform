import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { useMe } from '@/session';

export function OwnerAndName({
  owner,
  name,
  setOwner,
  setName,
  sending,
}: {
  owner: string;
  name: string;
  setOwner: (owner: string) => void;
  setName: (name: string) => void;
  sending: boolean;
}) {
  const owners = useMe().workflow_owners;
  return (
    <>
      <Select
        label="Owner"
        value={owner}
        options={owners.map((each) => ({ value: each, label: each }))}
        onChange={setOwner}
        disabled={sending}
        description="Yourself, or an org you can create workflows in."
      />
      <TextInput
        label="Name"
        value={name}
        onChange={setName}
        required
        readOnly={sending}
      />
    </>
  );
}
