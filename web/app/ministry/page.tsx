"use client";
import { AskThula } from "@/components/board";
import { FairnessPanel, PolicyLab } from "@/components/ministry";
import { PageHero } from "@/components/PageHero";
import { IconMinistry } from "@/components/lanka";
import { RoleGate } from "@/components/Shell";
import { useI18n } from "@/lib/i18n";

export default function MinistryPage() {
  const { t } = useI18n();
  return (
    <RoleGate roles={["ministry", "board", "admin"]}>
      <div className="space-y-4">
        <PageHero Icon={IconMinistry} title={t("view_ministry")} line={t("view_ministry_d")} />
        <PolicyLab />
        <FairnessPanel />
        <AskThula />
      </div>
    </RoleGate>
  );
}
