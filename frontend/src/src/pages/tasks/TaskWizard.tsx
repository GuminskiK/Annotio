import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { isAnnotationAnswer } from "@/api/annotations";
import { answerTypesForContent } from "./taskWizardHelpers";
import { TaskMediaFields } from "./TaskMediaFields";
import { TaskQuestionnaireFields } from "./TaskQuestionnaireFields";
import { TaskUploadRecovery } from "./TaskUploadRecovery";
import { TaskWizardSelect } from "./TaskWizardSelect";
import { useTaskWizard } from "./useTaskWizard";

export default function TaskWizard() {
  const {
    navigate, sourceTaskId, campaigns, files, setFiles, sourceResources, sourceLoading,
    questions, setQuestions, bulkMode, setBulkMode, questionnaireLock,
    unlimitedWorkerAssignments, setUnlimitedWorkerAssignments, error, uploadProgress,
    uploading, uploadDraft, resumeFiles, setResumeFiles, resumeError, setResumeError,
    resumeProgress, setResumeProgress, resuming, form, update, isQuestionnaire,
    isMedia, isChoiceAnswer, changeContentType, changeAnswerType, updateQuestion,
    submit, matchingResumeFiles, resumeUpload, discardUploadDraft,
  } = useTaskWizard();
  if (uploadDraft) {
    return <TaskUploadRecovery filesMatch={matchingResumeFiles !== null} {...{ uploadDraft, resumeFiles, setResumeFiles, setResumeError, setResumeProgress, resumeProgress, resumeError, resuming, discardUploadDraft, resumeUpload }} />;
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-3xl">
        <CardHeader>
          <CardTitle className="text-2xl font-semibold">
            Task wizard
          </CardTitle>
        </CardHeader>
        <CardContent>
          <form className="space-y-5" onSubmit={submit}>
            <div>
              <Label className="mb-2" htmlFor="task-campaign">Campaign</Label>
              <TaskWizardSelect
                id="task-campaign"
                value={form.campaign_id}
                onValueChange={(value) => update("campaign_id", value)}
                options={campaigns.map((campaign) => ({ value: campaign.id, label: campaign.title }))}
                placeholder="Select a campaign"
                required
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label className="mb-2" htmlFor="task-content-type">Input content type</Label>
                <TaskWizardSelect
                  id="task-content-type"
                  value={form.task_content_type}
                  disabled={questionnaireLock === "response" || uploading}
                  onValueChange={changeContentType}
                  options={[
                    { value: "text", label: "Text" },
                    { value: "image", label: "Image" },
                    { value: "video", label: "Video" },
                    { value: "audio", label: "Audio" },
                    { value: "questionnaire", label: "Questionnaire" },
                  ]}
                />
              </div>
              <div>
                <Label className="mb-2" htmlFor="task-answer-type">Response type</Label>
                <TaskWizardSelect
                  id="task-answer-type"
                  value={form.task_answer_type}
                  disabled={questionnaireLock === "content" || uploading}
                  onValueChange={changeAnswerType}
                  options={[
                    ...(form.task_answer_type === "annotation"
                      ? [{ value: "annotation", label: "annotation (legacy)" }]
                      : []),
                    ...answerTypesForContent(form.task_content_type).map((type) => ({ value: type, label: type.replace(/_/g, " ") })),
                  ]}
                />
              </div>
              <div>
                <Label className="mb-2">Reward per submission</Label>
                <Input
                  type="number"
                  min="0"
                  step="0.01"
                  value={form.reward}
                  onChange={(event) => update("reward", event.target.value)}
                  required
                />
              </div>
              <div>
                <Label className="mb-2">Time limit (min)</Label>
                <Input
                  type="number"
                  min="1"
                  value={form.time_limit_minutes}
                  onChange={(event) => update("time_limit_minutes", event.target.value)}
                  required
                />
              </div>
              <div>
                <Label className="mb-2">Required submissions</Label>
                <Input
                  type="number"
                  min="1"
                  value={form.required_assignments}
                  onChange={(event) => update("required_assignments", event.target.value)}
                  required
                />
              </div>
              <div>
                <Label className="mb-2">Submissions per person</Label>
                <Input
                  type="number"
                  min="1"
                  value={form.max_assignments_per_worker}
                  onChange={(event) =>
                    update("max_assignments_per_worker", event.target.value)
                  }
                  disabled={unlimitedWorkerAssignments}
                  required={!unlimitedWorkerAssignments}
                />
                <label className="mt-2 flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={unlimitedWorkerAssignments}
                    onChange={(event) =>
                      setUnlimitedWorkerAssignments(event.target.checked)
                    }
                  />
                  Unlimited
                </label>
              </div>
            </div>

            {!isQuestionnaire && (
              <div>
                <Label className="mb-2">Instructions / question</Label>
                <textarea
                  className="min-h-28 w-full rounded-md border bg-background px-3 py-2 text-sm"
                  value={form.instruction}
                  onChange={(event) => update("instruction", event.target.value)}
                  required
                />
              </div>
            )}

            {isChoiceAnswer && (
              <div>
                <Label className="mb-2">Response options, one per line</Label>
                <textarea
                  className="min-h-24 w-full rounded-md border bg-background px-3 py-2 text-sm"
                  value={form.options}
                  onChange={(event) => update("options", event.target.value)}
                  required
                />
              </div>
            )}

            {isAnnotationAnswer(form.task_answer_type) && (
              <div>
                <Label className="mb-2">Annotation labels, one per line</Label>
                <textarea
                  className="min-h-24 w-full rounded-md border bg-background px-3 py-2 text-sm"
                  value={form.options}
                  onChange={(event) => update("options", event.target.value)}
                  placeholder={"Object\nPerson\nVehicle"}
                  required
                />
                <p className="mt-1 text-xs text-muted-foreground">
                  Annotators use these labels for image regions, audio/video segments, and video tracks.
                </p>
              </div>
            )}

            {form.task_answer_type === "questionnaire" && (
              <TaskQuestionnaireFields {...{ questions, setQuestions, updateQuestion, uploading }} />
            )}

            {isMedia && (
              <TaskMediaFields contentType={form.task_content_type} {...{ sourceResources, files, setFiles, uploading, bulkMode, setBulkMode, sourceTaskId }} />
            )}

            {form.task_answer_type === "file" && (
              <p className="text-sm text-muted-foreground">
                Workers can upload up to 10 response files per question
                (images, audio, video, or PDF).
              </p>
            )}
            {uploadProgress !== null && (
              <div className="space-y-1">
                <progress
                  className="w-full"
                  max={100}
                  value={uploadProgress}
                  aria-label="File upload progress"
                />
                <p className="text-xs text-muted-foreground">
                  Uploading files: {Math.round(uploadProgress)}%
                </p>
              </div>
            )}
            {error && <p className="text-sm text-destructive">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" disabled={uploading} onClick={() => navigate("/tasks")}>
                Cancel
              </Button>
              <Button type="submit" disabled={uploading || sourceLoading}>
                {uploading
                  ? uploadProgress === null
                    ? "Creating tasks..."
                    : `Uploading ${Math.round(uploadProgress)}%`
                  : bulkMode
                    ? "Create task series"
                    : "Create task"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
