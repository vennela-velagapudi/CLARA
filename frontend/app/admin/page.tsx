import React, { Suspense } from "react";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { AdminConsoleView } from "@/components/admin/AdminConsoleView";
import { LoadingSkeleton } from "@/components/ui/Primitives";

export default function AdminPage() {
  return (
    <ProtectedRoute allowedRoles={["admin"]}>
      <Suspense fallback={<LoadingSkeleton rows={5} />}>
        <AdminConsoleView />
      </Suspense>
    </ProtectedRoute>
  );
}
