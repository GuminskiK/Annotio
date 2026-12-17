import { useCallback, useEffect, useRef, useState } from "react";

type Props = {
  assignmentId: string;
  savedAt: string | null;
  draftData: Record<string, unknown>;
  review: boolean;
  uploadingFiles: boolean;
  onSaveDraft?: (draft: Record<string, unknown>) => Promise<string>;
};

export function useAssignmentDraft({
  assignmentId, savedAt, draftData, review, uploadingFiles, onSaveDraft,
}: Props) {
  const [draftSaving, setDraftSaving] = useState(false);
  const [draftError, setDraftError] = useState("");
  const [draftSavedAt, setDraftSavedAt] = useState<string | null>(
    savedAt || null,
  );
  const [draftRevision, setDraftRevision] = useState(0);
  const draftRevisionRef = useRef(0);
  const savedRevisionRef = useRef(0);
  const saveInFlightRef = useRef<Promise<void> | null>(null);
  const latestDraftRef = useRef<Record<string, unknown>>({});
  const saveDraftRef = useRef<() => Promise<void>>(async () => { });

  useEffect(() => {
    latestDraftRef.current = draftData;
  }, [draftData]);

  const markDraftChanged = () => {
    const revision = draftRevisionRef.current + 1;
    draftRevisionRef.current = revision;
    setDraftRevision(revision);
  };

  const resetDraftState = useCallback((timestamp: string | null) => {
    setDraftSavedAt(timestamp);
    draftRevisionRef.current = 0;
    savedRevisionRef.current = 0;
    setDraftRevision(0);
    setDraftError("");
  }, []);

  const saveDraft = useCallback(async () => {
    if (review || !onSaveDraft || uploadingFiles) return;
    if (saveInFlightRef.current) {
      await saveInFlightRef.current;
      if (savedRevisionRef.current < draftRevisionRef.current) {
        await saveDraftRef.current();
      }
      return;
    }
    if (savedRevisionRef.current >= draftRevisionRef.current) return;

    const revision = draftRevisionRef.current;
    const snapshot = latestDraftRef.current;
    let savedSuccessfully = false;
    setDraftSaving(true);
    setDraftError("");
    const request = onSaveDraft(snapshot)
      .then((savedAt) => {
        savedSuccessfully = true;
        savedRevisionRef.current = revision;
        setDraftSavedAt(savedAt);
      })
      .catch(() => {
        setDraftError("Could not save your progress. It will be retried.");
      });
    saveInFlightRef.current = request;
    try {
      await request;
    } finally {
      saveInFlightRef.current = null;
      setDraftSaving(false);
    }
    if (savedSuccessfully && savedRevisionRef.current < draftRevisionRef.current) {
      await saveDraftRef.current();
    }
  }, [onSaveDraft, review, uploadingFiles]);

  useEffect(() => {
    saveDraftRef.current = saveDraft;
  }, [saveDraft]);

  useEffect(() => {
    if (review || !onSaveDraft || draftRevision <= savedRevisionRef.current) {
      return;
    }
    const timeoutId = window.setTimeout(
      () => void saveDraftRef.current(),
      1_500,
    );
    return () => window.clearTimeout(timeoutId);
  }, [draftRevision, onSaveDraft, review]);

  useEffect(() => {
    if (review || !onSaveDraft) return;
    const intervalId = window.setInterval(() => {
      if (draftRevisionRef.current > savedRevisionRef.current) {
        void saveDraftRef.current();
      }
    }, 30_000);
    const saveOnHide = () => {
      if (
        document.visibilityState === "hidden" &&
        draftRevisionRef.current > savedRevisionRef.current
      ) {
        void saveDraftRef.current();
      }
    };
    document.addEventListener("visibilitychange", saveOnHide);
    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", saveOnHide);
    };
  }, [onSaveDraft, review, assignmentId]);

  return {
    draftSaving, draftError, draftSavedAt, draftRevision, savedRevisionRef,
    saveDraftRef, markDraftChanged, resetDraftState,
  };
}
