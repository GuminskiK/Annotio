import type { Dispatch, SetStateAction } from "react";
import { useNavigate } from "react-router-dom";
import type { Campaign } from "@/api/campaigns";
import type { Task } from "@/api/tasks";
import { TaskTitleCell, TaskTypeCells } from "@/components/custom/TaskTableCells";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

type Props = {
  campaign: Campaign;
  tasks: Task[];
  isOwner: boolean;
  isEditable: boolean;
  exportNewOnly: boolean;
  setExportNewOnly: Dispatch<SetStateAction<boolean>>;
  handleCampaignExport: () => void;
  handleCampaignZipExport: () => void;
  zipExportPending: boolean;
};

export function CampaignTaskList({ campaign, tasks, isOwner, isEditable, exportNewOnly, setExportNewOnly, handleCampaignExport, handleCampaignZipExport, zipExportPending }: Props) {
  const navigate = useNavigate();
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Campaign tasks</h2>
        {isOwner && (
          <div className="flex flex-wrap gap-2">
            {isEditable && (
              <Button onClick={() => navigate(`/tasks/new?campaign_id=${campaign.id}`)}>
                Add task
              </Button>
            )}
            <Dialog>
              <DialogTrigger asChild>
                <Button variant="outline">Export results</Button>
              </DialogTrigger>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>Export results</DialogTitle>
                  <DialogDescription>Choose which results to export and select a format.</DialogDescription>
                </DialogHeader>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={exportNewOnly}
                    onChange={(event) => setExportNewOnly(event.target.checked)}
                  />
                  Only new
                </label>
                <div className="flex flex-wrap gap-2">
                  <Button variant="outline" onClick={() => void handleCampaignExport()}>
                    Download JSON
                  </Button>
                  <Button onClick={() => void handleCampaignZipExport()} disabled={zipExportPending}>
                    {zipExportPending ? "Preparing..." : "Prepare full ZIP"}
                  </Button>
                </div>
              </DialogContent>
            </Dialog>
          </div>
        )}
      </div>
      {tasks.length === 0 ? (
        <Card><CardContent className="p-6 text-sm text-muted-foreground">This campaign has no tasks yet.</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[700px] text-left text-sm">
                <thead className="border-b text-muted-foreground">
                  <tr>
                    <th className="p-4">Task</th>
                    <th className="p-4">Availability</th>
                    <th className="p-4">Reward</th>
                    <th className="p-4">Required submissions</th>
                    <th className="p-4">Content</th>
                    <th className="p-4">Response</th>
                    <th className="p-4" />
                  </tr>
                </thead>
                <tbody>
                  {tasks.map((task) => (
                    <tr key={task.id} className="border-b last:border-0">
                      <TaskTitleCell task={task} />
                      <td className="p-4">{task.active ? "Active" : "Ended"}</td>
                      <td className="p-4">{task.reward}</td>
                      <td className="p-4">{task.required_assignments}</td>
                      <TaskTypeCells task={task} />
                      <td className="p-4">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => navigate(`/tasks/${task.id}/details`)}
                        >
                          Details
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}
    </section>
  );
}
