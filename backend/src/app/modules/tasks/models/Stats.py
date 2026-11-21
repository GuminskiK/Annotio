from sqlmodel import Field, Relationship, SQLModel
from uuid import UUID

class TaskStats(SQLModel):

    task_id: UUID
    campaign_id: UUID

    required_assignments: int

    accepted_assignments: int
    submitted_assignments: int
    reserved_assignments: int
    rejected_assignments: int
    expired_assignments: int

    progress_percentage: float


class CampaignStats(SQLModel):

    campaign_id: UUID

    total_tasks: int
    total_required_assignments: int

    total_accepted_assignments: int
    total_submitted_assignments: int
    total_reserved_assignments: int
    total_rejected_assignments: int
    total_expired_assignments: int

    overall_progress_percentage: float