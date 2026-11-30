import { TimelineView } from "@/components/clinical/TimelineView";

export default async function PatientTimelinePage({
  params,
}: {
  params: Promise<{ subject_id: string }>;
}) {
  const { subject_id } = await params;
  return <TimelineView subjectId={Number(subject_id)} />;
}
