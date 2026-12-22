import type { MediaAnnotationDocument } from "@/api/annotations";

export type TaskContentType =
  | "text"
  | "image"
  | "video"
  | "audio"
  | "questionnaire";
export type TaskAnswerType =
  | "text"
  | "single_choice"
  | "multiple_choice"
  | "file"
  | "questionnaire"
  | "annotation"
  | "box_annotation"
  | "range_annotation";

export type QuestionnaireQuestion = {
  id: string;
  prompt: string;
  answer_type: "text" | "single_choice" | "multiple_choice";
  options?: string[];
};

export type Task = {
  id: string;
  campaign_id: string;
  campaign_title?: string;
  active: boolean;
  owner_id: string;
  reward: string;
  time_limit_minutes: number;
  required_assignments: number;
  max_assignments_per_worker: number | null;
  task_content_type: TaskContentType;
  task_answer_type: TaskAnswerType;
  data_json: {
    instruction?: string;
    options?: string[];
    questions?: QuestionnaireQuestion[];
    annotation_labels?: string[];
    [key: string]: unknown;
  };
};

export type TaskPage = {
  items: Task[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
};

export type AssignmentView = {
  assignment_id: string;
  task_id: string;
  status: string;
  expires_at: string;
  task_content_type: TaskContentType;
  task_answer_type: TaskAnswerType;
  data_json: {
    instruction?: string;
    options?: string[];
    questions?: QuestionnaireQuestion[];
    annotation_labels?: string[];
    [key: string]: unknown;
  };
  resource_files: {
    id: string;
    question_key: string | null;
    original_name: string;
    content_type: string | null;
    url: string;
  }[];
  draft_data_json?: {
    answer?: string | string[];
    answers?: Record<string, string | string[]>;
    annotation?: MediaAnnotationDocument;
  } | null;
  draft_updated_at?: string | null;
  result_data_json?: {
    answer?: string | string[];
    answers?: Record<string, string | string[]>;
    annotation?: MediaAnnotationDocument;
  } | null;
  result_files: ResponseFile[];
};

export type Assignment = { id: string; expires_at: string };
export type ResponseFile = {
  id: string;
  question_key: string;
  original_name: string;
  content_type: string;
  size_bytes: number;
  url: string;
};

export type TaskResource = {
  id: string;
  question_key: string | null;
  original_name: string;
  content_type: string | null;
  size_bytes: number | null;
};

export type TaskFilters = {
  page: number;
  page_size: number;
  reward_min?: string;
  reward_max?: string;
  time_limit_min?: string;
  time_limit_max?: string;
  reward_order?: "asc" | "desc";
  time_order?: "asc" | "desc";
  task_content_type?: TaskContentType;
  task_answer_type?: TaskAnswerType;
  owner_id?: string;
  campaign_id?: string;
  available_only?: boolean;
};

export type TaskStats = {
  task_id: string;
  campaign_id: string;
  required_assignments: number;
  accepted_assignments: number;
  submitted_assignments: number;
  reserved_assignments: number;
  rejected_assignments: number;
  expired_assignments: number;
  progress_percentage: number;
};

export type ExportJob = {
  id: string;
  task_id: string | null;
  campaign_id: string | null;
  new_only: boolean;
  status: "QUEUED" | "PROCESSING" | "READY" | "DOWNLOADED" | "FAILED" | "EXPIRED";
  progress_percentage: number;
  size_bytes: number | null;
  created_at: string;
  expires_at: string | null;
  downloaded_at: string | null;
  error_message: string | null;
};
