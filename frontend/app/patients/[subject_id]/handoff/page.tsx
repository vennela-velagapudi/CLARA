import { HandoffSummaryView } from "@/components/clinical/HandoffSummaryView";

export default async function PatientHandoffPage({
  params,
}: {
  params: Promise<{ subject_id: string }>;
}) {
  const { subject_id } = await params;
  return <HandoffSummaryView subjectId={Number(subject_id)} />;
}
