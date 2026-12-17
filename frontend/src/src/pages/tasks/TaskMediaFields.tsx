import type { Dispatch, SetStateAction } from "react";
import type { TaskResource } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { SelectedFile } from "./taskWizardHelpers";

type Props = {
  contentType: string;
  sourceResources: TaskResource[];
  files: SelectedFile[];
  setFiles: Dispatch<SetStateAction<SelectedFile[]>>;
  uploading: boolean;
  bulkMode: boolean;
  setBulkMode: Dispatch<SetStateAction<boolean>>;
  sourceTaskId: string | null;
};

export function TaskMediaFields({ contentType, sourceResources, files, setFiles, uploading, bulkMode, setBulkMode, sourceTaskId }: Props) {
  return (
    <section className="space-y-3 rounded-lg border p-4">
      <Label>Input files</Label>
      {sourceResources.length > 0 && (
        <div className="space-y-1 text-sm text-muted-foreground">
          <p>Source files will be attached to the copied task:</p>
          <ul className="list-inside list-disc">
            {sourceResources.map((resource) => (
              <li key={resource.id}>{resource.original_name}</li>
            ))}
          </ul>
        </div>
      )}
      <Input
        type="file"
        accept={`${contentType}/*`}
        multiple
        disabled={uploading}
        onChange={(event) => {
          const selected = Array.from(event.currentTarget.files || []);
          setFiles((current) => [
            ...current,
            ...selected.map((file) => ({
              id: crypto.randomUUID(),
              file,
            })),
          ]);
          event.currentTarget.value = "";
        }}
      />
      {files.map(({ id, file }) => (
        <div
          key={id}
          className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm"
        >
          <span className="min-w-0 truncate">
            {file.name} · {(file.size / (1024 * 1024)).toFixed(1)} MB
          </span>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={uploading}
            onClick={() =>
              setFiles((current) =>
                current.filter((selectedFile) => selectedFile.id !== id),
              )
            }
          >
            Remove
          </Button>
        </div>
      ))}
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={bulkMode}
          disabled={uploading || Boolean(sourceTaskId)}
          onChange={(event) => setBulkMode(event.target.checked)}
        />
        Create a separate task for each file
      </label>
    </section>
  );
}
