"use client";
import { AskThula } from "@/components/board";
import { FairnessPanel, PolicyLab } from "@/components/ministry";
import { RoleGate } from "@/components/Shell";

export default function MinistryPage() {
  return (
    <RoleGate roles={["ministry", "board", "admin"]}>
      <div className="space-y-4">
        <PolicyLab />
        <FairnessPanel />
        <AskThula />
      </div>
    </RoleGate>
  );
}
