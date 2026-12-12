// B14: the words for a refusal. The core's reasons are English and embed the team's label; the UI derives a
// reason code from the data (`choiceFor`) and says it in the app language. The core's text is only the fallback
// (a refusal the UI did not foresee, e.g. the record changed meanwhile).
import { t } from "./i18n/index.svelte";
import type { TeamReason } from "./record-team";

export function teamReasonText(reason: TeamReason | null, fallback = ""): string {
  switch (reason?.code) {
    case "join":
      return t("team.reason.join");
    case "members":
      return t("team.reason.members", { team: reason.team });
    case "claimOwn":
      return t("team.reason.claimOwn");
    case "noRelease":
      return t("team.reason.noRelease");
    default:
      return fallback;
  }
}
