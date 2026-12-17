import type { AssignmentView, QuestionnaireQuestion, ResponseFile } from "@/api/tasks";

export function ResponseFilePreview({ file }: { file: ResponseFile }) {
  if (file.content_type.startsWith("image/")) {
    return <img src={file.url} alt={file.original_name} className="max-h-96 max-w-full object-contain" />;
  }
  if (file.content_type.startsWith("audio/")) {
    return <audio controls preload="metadata" src={file.url} className="w-full" />;
  }
  if (file.content_type.startsWith("video/")) {
    return <video controls preload="metadata" src={file.url} className="max-h-96 w-full rounded-md bg-black" />;
  }
  return (
    <a className="text-primary underline" href={file.url} target="_blank" rel="noreferrer">
      Download {file.original_name}
    </a>
  );
}

export function QuestionnaireResource({
  file,
}: {
  file: AssignmentView["resource_files"][number];
}) {
  if (file.content_type?.startsWith("image/")) {
    return (
      <img
        src={file.url}
        alt={file.original_name}
        className="max-h-[28rem] max-w-full rounded-md object-contain"
      />
    );
  }

  if (file.content_type?.startsWith("video/")) {
    return (
      <video
        controls
        preload="metadata"
        src={file.url}
        className="max-h-[28rem] w-full rounded-md bg-black"
      />
    );
  }

  if (file.content_type?.startsWith("audio/")) {
    return <audio controls preload="metadata" src={file.url} className="w-full" />;
  }
  return (
    <a className="text-primary underline" href={file.url} target="_blank" rel="noreferrer">
      Open {file.original_name}
    </a>
  );
}

export function ResponseFilesPreview({
  files,
  questions,
}: {
  files: ResponseFile[];
  questions: QuestionnaireQuestion[];
}) {
  return (
    <section className="space-y-3 border-t pt-4">
      <h3 className="font-medium">Response files</h3>
      {files.map((file) => (
        <div key={file.id} className="space-y-2 rounded-md border p-3">
          <p className="text-xs text-muted-foreground">
            {file.question_key === "answer"
              ? "Response"
              : questions.find((question) => question.id === file.question_key)?.prompt ||
              file.question_key}
          </p>
          <p className="text-sm">{file.original_name}</p>
          <ResponseFilePreview file={file} />
        </div>
      ))}
    </section>
  );
}

