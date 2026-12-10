"use client";
import { useCallback, useState } from "react";
import { PageHero } from "@/components/PageHero";
import { IconTeacher } from "@/components/lanka";
import { RoleGate } from "@/components/Shell";
import { ApplyForm, AppealDraft, IntakeUpload, LetterView, MyStatus, SahayaChat, WhyNotMine, type ApplyDraft, type IntakeJob } from "@/components/teacher";
import { Section, Tabs } from "@/components/ui";
import { VoiceSession } from "@/components/VoiceSession";
import { useI18n } from "@/lib/i18n";

type Tab = "assistant" | "apply" | "status" | "letter";
type Prefill = Partial<ApplyDraft>;
const REASONS = ["medical", "spouse", "hardship_service", "children_schooling", "other"];

export default function TeacherPage() {
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>("assistant");
  const [prefill, setPrefill] = useState<Prefill | undefined>();
  const [prefillN, setPrefillN] = useState(0);
  // An upload awaiting confirmation pre-fills the form; confirming it posts to /intake/jobs/{id}/confirm.
  const onExtracted = useCallback((job: IntakeJob) => {
    const x = job.result;
    if (!x) return;
    setPrefill({
      schools: (x.preferred_schools || []).slice(0, 5),
      reason: (REASONS.includes(x.reason) ? x.reason : "other") as ApplyDraft["reason"],
      evidence_ok: false,
      job_id: job.id,
      school_choices: x.school_choices,
      needs_officer_judgement: x.needs_officer_judgement,
    });
    setPrefillN((n) => n + 1);
  }, []);
  return (
    <RoleGate roles={["teacher", "admin"]}>
      <div className="mx-auto max-w-3xl space-y-4">
        <PageHero Icon={IconTeacher} title={t("view_teacher")} line={t("view_teacher_d")} />
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "assistant", label: t("sahaya") },
            { id: "apply", label: t("apply") },
            { id: "status", label: t("my_status") },
            { id: "letter", label: t("my_letter") },
          ]}
        />
        {tab === "assistant" && (
          <>
            <Section title={t("sahaya")}>
              <SahayaChat />
            </Section>
            <Section title={t("voice")}>
              <VoiceSession />
            </Section>
          </>
        )}
        {tab === "apply" && (
          <>
            <Section title={t("upload_form")}>
              <IntakeUpload onExtracted={onExtracted} />
            </Section>
            <Section title={t("apply")}>
              <ApplyForm key={prefillN} prefill={prefill} />
            </Section>
          </>
        )}
        {tab === "status" && (
          <Section title={t("my_status")}>
            <MyStatus />
          </Section>
        )}
        {tab === "letter" && (
          <>
            <Section title={t("my_letter")}>
              <LetterView />
            </Section>
            <Section title={t("why_not")}>
              <WhyNotMine />
            </Section>
            <Section title={t("appeal_draft")}>
              <AppealDraft />
            </Section>
          </>
        )}
      </div>
    </RoleGate>
  );
}
