export type UploadSession = {
  id: string;
  status: "pending" | "completed" | "aborted";
  part_size_bytes: number;
  uploaded_parts: number[];
  file_id: string | null;
};

export type UploadResult = {
  file_id: string;
  original_name: string;
  content_type: string;
  size_bytes: number;
};

export type UploadTarget =
  | { purpose: "task_resource"; task_id: string; question_key?: string }
  | {
      purpose: "assignment_response";
      assignment_id: string;
      question_key: string;
    };

export type UploadFileIdentity = {
  name: string;
  size: number;
  lastModified: number;
  type: string;
};
