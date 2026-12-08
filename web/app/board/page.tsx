"use client";
import { useState } from "react";
import { AppealsPanel, AskThula, PlanPanel, RulebookStudio } from "@/components/board";
import { RoleGate } from "@/components/Shell";
import { Tabs } from "@/components/ui";
import { useI18n } from "@/lib/i18n";

type Tab = "rules" | "plan" | "appeals" | "ask";

export default function BoardPage() {
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>("plan");
  return (
    <RoleGate roles={["board", "admin"]}>
      <div className="space-y-4">
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "rules", label: t("rulebook") },
            { id: "plan", label: t("plan") },
            { id: "appeals", label: t("appeals") },
            { id: "ask", label: t("ask_thula") },
          ]}
        />
        {tab === "rules" && <RulebookStudio />}
        {tab === "plan" && <PlanPanel />}
        {tab === "appeals" && <AppealsPanel />}
        {tab === "ask" && <AskThula />}
      </div>
    </RoleGate>
  );
}
