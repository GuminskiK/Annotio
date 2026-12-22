import type { Dispatch, SetStateAction } from "react";
import type { AssignmentView } from "@/api/tasks";
import { isAnnotationAnswer } from "@/api/annotations";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

type Props = {
  view: AssignmentView;
  instruction: string;
  mediaIndex: number;
  setMediaIndex: Dispatch<SetStateAction<number>>;
};

export function AssignmentContent({ view, instruction, mediaIndex, setMediaIndex }: Props) {
  return (
    <Card>
      <CardHeader><CardTitle>Task content</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        <p className="whitespace-pre-wrap text-base">{instruction || "No additional instructions."}</p>
        {!isAnnotationAnswer(view.task_answer_type) &&
          view.task_content_type === "image" &&
          view.resource_files.length > 0 && (
            <div className="space-y-3">
              <div className="flex min-h-64 items-center justify-center rounded-lg bg-muted p-3">
                <img
                  src={view.resource_files[mediaIndex].url}
                  alt={view.resource_files[mediaIndex].original_name}
                  className="max-h-[28rem] max-w-full object-contain"
                />
              </div>
              {view.resource_files.length > 1 && (
                <div className="flex items-center justify-between">
                  <Button variant="outline" disabled={mediaIndex === 0} onClick={() => setMediaIndex((index) => index - 1)}>Previous</Button>
                  <span className="text-sm text-muted-foreground">{mediaIndex + 1} / {view.resource_files.length}</span>
                  <Button variant="outline" disabled={mediaIndex === view.resource_files.length - 1} onClick={() => setMediaIndex((index) => index + 1)}>Next</Button>
                </div>
              )}
            </div>
          )}
        {!isAnnotationAnswer(view.task_answer_type) &&
          view.task_content_type === "video" &&
          view.resource_files.map((file) => (
            <video key={file.id} className="max-h-[28rem] w-full rounded-lg bg-black" controls preload="metadata" src={file.url} />
          ))}
        {!isAnnotationAnswer(view.task_answer_type) &&
          view.task_content_type === "audio" &&
          view.resource_files.map((file) => (
            <div key={file.id} className="space-y-1">
              <p className="text-sm text-muted-foreground">{file.original_name}</p>
              <audio className="w-full" controls preload="metadata" src={file.url} />
            </div>
          ))}
      </CardContent>
    </Card>
  );
}
