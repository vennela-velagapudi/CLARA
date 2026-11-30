import { LabTrendsView } from "@/components/clinical/LabTrendsView";

export default async function PatientLabsPage({
  params,
}: {
  params: Promise<{ subject_id: string }>;
}) {
  const { subject_id } = await params;
  return <LabTrendsView subjectId={Number(subject_id)} />;
}
