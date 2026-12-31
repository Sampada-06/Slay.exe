import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap transition-colors",
  {
    variants: {
      variant: {
        default: "border-indigo-200 bg-indigo-50 text-indigo-800",
        secondary: "border-teal-200 bg-teal-50 text-teal-800",
        neutral: "border-slate-200 bg-slate-100 text-slate-700",
        info: "border-blue-200 bg-blue-50 text-blue-700",
        warning: "border-amber-200 bg-amber-50 text-amber-800",
        success: "border-emerald-200 bg-emerald-50 text-emerald-700",
        destructive: "border-red-200 bg-red-50 text-red-700",
        purple: "border-purple-200 bg-purple-50 text-purple-700",
        outline: "border-slate-200 bg-white text-slate-700",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
);

export type BadgeVariant = NonNullable<VariantProps<typeof badgeVariants>["variant"]>;

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

export function statusBadgeVariant(status: string): BadgeVariant {
  switch (status) {
    case "SUBMITTED":
      return "neutral";
    case "ASSIGNED":
    case "IN_PROGRESS":
    case "VALIDATION_PENDING":
      return "info";
    case "RESOLUTION_SUBMITTED":
      return "warning";
    case "RESOLVED":
    case "CLOSED":
      return "success";
    case "ESCALATED":
    case "REJECTED":
      return "destructive";
    case "ON_HOLD":
      return "warning";
    case "REOPENED":
    case "DISPUTED":
      return "purple";
    default:
      return "neutral";
  }
}
