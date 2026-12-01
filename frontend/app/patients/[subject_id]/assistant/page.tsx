import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { ClinicalAssistantView } from "@/components/assistant/ClinicalAssistantView";

export default async function PatientAssistantPage({
  params,
}: {
  params: Promise<{ subject_id: string }>;
}) {
  const { subject_id } = await params;
  return (
    <ProtectedRoute allowedRoles={["doctor", "admin"]}>
      <ClinicalAssistantView subjectId={Number(subject_id)} />
    </ProtectedRoute>
  );
}
