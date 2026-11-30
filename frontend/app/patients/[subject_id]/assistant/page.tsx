import { ClinicalAssistantView } from "@/components/assistant/ClinicalAssistantView";

export default async function PatientAssistantPage({
  params,
}: {
  params: Promise<{ subject_id: string }>;
}) {
  const { subject_id } = await params;
  return <ClinicalAssistantView subjectId={Number(subject_id)} />;
}
