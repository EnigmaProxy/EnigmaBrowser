// EnigmaProxy package status as reported by `enigmaproxy packages --details` (see customer_api.Package.status).
import type { CustomerPackage } from "./types";

export type PackageState = NonNullable<CustomerPackage["status"]>;

/** Expired and used-up packages are hidden from the list unless the user asks to see them. */
export function isRetired(p: CustomerPackage): boolean {
  return p.status === "expired" || p.status === "used_up";
}

export function splitPackages(list: CustomerPackage[]): { current: CustomerPackage[]; retired: CustomerPackage[] } {
  return { current: list.filter((p) => !isRetired(p)), retired: list.filter(isRetired) };
}

export const STATUS_LABEL: Readonly<Record<PackageState, string>> = {
  active: "Active",
  expired: "Expired",
  used_up: "Used up",
  unknown: "Unknown",
};

export const STATUS_TONE: Readonly<Record<PackageState, "success" | "danger" | "warning" | undefined>> = {
  active: "success",
  expired: "danger",
  used_up: "warning",
  unknown: undefined,
};
