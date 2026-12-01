import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { SecurityOverviewView } from "@/components/admin/SecurityOverviewView";

export default function SecurityPage() {
  return (
    <ProtectedRoute allowedRoles={["admin", "auditor"]}>
      <SecurityOverviewView />
    </ProtectedRoute>
  );
}
