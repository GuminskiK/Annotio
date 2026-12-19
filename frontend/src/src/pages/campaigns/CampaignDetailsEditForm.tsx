import { useState } from "react";
import type { FormEvent } from "react";
import { Pencil } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

type Props = {
  field: "title" | "description";
  value: string;
  onSave: (field: "title" | "description", value: string) => Promise<boolean>;
};

export function CampaignDetailsEditForm({ field, value, onSave }: Props) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(value);
  const [pending, setPending] = useState(false);
  const label = field === "title" ? "Title" : "Description";

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setPending(true);
    try {
      if (await onSave(field, draft)) setOpen(false);
    } finally {
      setPending(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(nextOpen) => {
      if (nextOpen) setDraft(value);
      setOpen(nextOpen);
    }}>
      <DialogTrigger asChild>
        <Button type="button" variant="ghost" size="icon-xs" aria-label={`Edit campaign ${field}`}>
          <Pencil />
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit campaign {field}</DialogTitle>
        </DialogHeader>
        <form className="space-y-4" onSubmit={(event) => void handleSubmit(event)}>
          <label className="block space-y-1 text-sm">
            {field === "title" ? (
              <Input required value={draft} onChange={(event) => setDraft(event.target.value)} />
            ) : (
              <textarea
                required
                className="min-h-24 w-full rounded-md border bg-background px-3 py-2"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
              />
            )}
          </label>
          <Button type="submit" disabled={pending}>{pending ? "Saving..." : "Save"}</Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
