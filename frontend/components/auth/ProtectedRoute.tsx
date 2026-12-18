"use client";

import React, { useEffect } from "react";
import { useRouter } from "next/navigation";
import { getAccessToken } from "@/lib/auth";

interface ProtectedRouteProps {
  children: React.ReactNode;
  allowDemoBypass?: boolean;
}

export function ProtectedRoute({
  children,
  allowDemoBypass = false,
}: ProtectedRouteProps) {
  const router = useRouter();
  const hasToken = typeof window !== "undefined" ? Boolean(getAccessToken()) : false;
  const authorized = hasToken || allowDemoBypass;

  useEffect(() => {
    if (!authorized) {
      router.replace("/login");
    }
  }, [authorized, router]);

  if (!authorized) {
    return (
      <div className="mx-auto max-w-4xl p-6 text-sm text-muted-foreground">
        Oturum doğrulanıyor...
      </div>
    );
  }

  return <>{children}</>;
}

export default ProtectedRoute;
