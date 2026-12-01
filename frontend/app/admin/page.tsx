import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { AdminConsoleView } from "@/components/admin/AdminConsoleView";

export default function AdminPage() {
  return (
    <ProtectedRoute allowedRoles={["admin"]}>
      <AdminConsoleView />
    </ProtectedRoute>
  );
}
