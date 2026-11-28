import { useSession } from "../App";
import { useT } from "../i18n";

export default function SettingsPage() {
  const t = useT();
  const { sessionId, sessionLabel, npub } = useSession();

  return (
    <div className="w-[85%] mx-auto">
      <h1 className="text-xl font-semibold mb-6 text-stone-800">{t("views.settings.title")}</h1>

      {sessionId && (
        <div className="bg-white border border-stone-200 rounded-xl p-5 mb-4">
          <div className="text-xs font-semibold text-stone-400 uppercase tracking-wider mb-3">
            {t("views.settings.currentSession")}
          </div>
          <div className="text-sm font-medium text-stone-700">{sessionLabel}</div>
          <div className="font-mono text-xs text-stone-400 mt-1 break-all">{sessionId}</div>
        </div>
      )}

      <div className="bg-white border border-stone-200 rounded-xl p-5">
        <div className="text-xs font-semibold text-stone-400 uppercase tracking-wider mb-3">
          {t("views.settings.about")}
        </div>
        <div className="text-xs text-stone-500 space-y-1.5">
          <div>{t("views.settings.aboutWhat")}</div>
          <div>{t("views.settings.aboutPowered")}</div>
          <div className="text-stone-400">
            {t("views.settings.identity")} <span className="font-mono">{npub?.slice(0, 24)}&hellip;</span>
          </div>
          <div className="text-stone-400">
            {t("views.settings.sharing")}
          </div>
        </div>
      </div>
    </div>
  );
}
