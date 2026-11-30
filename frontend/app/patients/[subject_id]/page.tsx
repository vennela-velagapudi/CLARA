import { PatientProfileView } from "@/components/patients/PatientProfileView";

export default async function PatientProfilePage({
  params,
}: {
  params: Promise<{ subject_id: string }>;
}) {
  const { subject_id } = await params;
  return <PatientProfileView subjectId={Number(subject_id)} />;
}
