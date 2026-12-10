"use client";
import { useState } from "react";
import { AppealsPanel, AskThula, AuditLog, PlanPanel, RulebookStudio } from "@/components/board";
import { PageHero } from "@/components/PageHero";
import { IconBoard } from "@/components/lanka";
import { RoleGate } from "@/components/Shell";
import { Tabs } from "@/components/ui";
import { useI18n } from "@/lib/i18n";

type Tab = "rules" | "plan" | "appeals" | "ask" | "audit";

export default function BoardPage() {
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>("plan");
  return (
    <RoleGate roles={["board", "admin"]}>
      <div className="space-y-4">
        <PageHero Icon={IconBoard} title={t("view_board")} line={t("view_board_d")} />
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "rules", label: t("rulebook") },
            { id: "plan", label: t("plan") },
            { id: "appeals", label: t("appeals") },
            { id: "ask", label: t("ask_thula") },
            { id: "audit", label: t("audit_log") },
          ]}
        />
        {tab === "rules" && <RulebookStudio />}
        {tab === "plan" && <PlanPanel />}
        {tab === "appeals" && <AppealsPanel />}
        {tab === "ask" && <AskThula />}
        {tab === "audit" && <AuditLog />}
      </div>
    </RoleGate>
  );
}
