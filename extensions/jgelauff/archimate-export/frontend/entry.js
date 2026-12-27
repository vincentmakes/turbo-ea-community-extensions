import { BUNDLES, appLocale, bundleLang, translate } from "./i18n.js";

const { React, mui, api, useTranslation } = window.TurboEA.sdk;
const h = React.createElement;

const KEY = "local-jgelauff--archimate-export";

function ArchimateExportPage() {
  // Turbo EA's own language setting (react-i18next from the host app). The
  // extension has no language picker of its own: it always follows the app.
  const { i18n } = useTranslation();
  const lang = bundleLang((i18n && i18n.language) || appLocale());
  const bundle = BUNDLES[lang] || BUNDLES.en;
  const t = (key) => translate(bundle, key);

  const [busy, setBusy] = React.useState(false);
  const [report, setReport] = React.useState(null);
  const [error, setError] = React.useState(null);
  const [includeArchived, setIncludeArchived] = React.useState(false);
  const [includeDiagrams, setIncludeDiagrams] = React.useState(false);
  const [archimateOnly, setArchimateOnly] = React.useState(false);
  const [looseArchimate, setLooseArchimate] = React.useState(false);

  const run = async () => {
    setBusy(true);
    setError(null);
    setReport(null);
    try {
      // The SDK bridge does not return the ArchiMate mapping; the core
      // metamodel endpoints do. The signed-in user's session goes along.
      const [cardTypes, relationTypes] = await Promise.all([
        api.get("/metamodel/types"),
        api.get("/metamodel/relation-types"),
      ]);
      // Diagrams: the SDK has no diagrams bridge, so the list and each payload
      // come along from the core endpoints with the user's own session.
      let diagrams = [];
      if (includeDiagrams) {
        const list = await api.get("/diagrams");
        const rows = Array.isArray(list) ? list : (list && list.items) || [];
        diagrams = await Promise.all(
          rows.map((row) => api.get("/diagrams/" + row.id))
        );
      }
      const res = await api.post("/ext/" + KEY + "/export/archimate", {
        include_archived: includeArchived,
        include_diagrams: includeDiagrams,
        diagrams_archimate_only: archimateOnly,
        diagrams_loose_archimate: looseArchimate,
        // Every element gets a property with the link to its Turbo EA card;
        // the origin of this page is the base of that link.
        card_link_property: true,
        base_url:
          typeof window !== "undefined" && window.location
            ? window.location.origin
            : "",
        name: "Turbo EA repository",
        card_types: cardTypes,
        relation_types: relationTypes,
        diagrams,
      });
      const blob = new Blob([res.xml], { type: "application/xml" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename || "turbo-ea-archimate-exchange.xml";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setReport(res.report || null);
    } catch (e) {
      setError(e && e.message ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  // One checkbox row; the diagram-related ones are indented under the
  // "Export diagrams as views" option and disabled while it is off.
  const option = (checked, setChecked, labelKey, indented, disabled) =>
    h(
      mui.FormControlLabel,
      {
        sx: indented ? { ml: 3, alignItems: "flex-start" } : { alignItems: "flex-start" },
        control: h(mui.Checkbox, {
          checked: checked,
          disabled: !!disabled,
          onChange: (e) => setChecked(e.target.checked),
        }),
        label: h(
          mui.Typography,
          { variant: "body2", sx: { pt: 1.2, lineHeight: 1.4 } },
          t(labelKey)
        ),
      }
    );

  return h(
    mui.Box,
    { sx: { p: 3, maxWidth: 720 } },
    h(mui.Typography, { variant: "h5", gutterBottom: true }, t("page.title")),
    h(
      mui.Typography,
      { variant: "body2", color: "text.secondary", sx: { mb: 2 } },
      t("page.description")
    ),
    h(
      mui.Box,
      { sx: { display: "flex", flexDirection: "column", alignItems: "flex-start", gap: 0.5, mb: 1 } },
      option(includeArchived, setIncludeArchived, "page.includeArchived", false, false),
      option(includeDiagrams, setIncludeDiagrams, "page.includeDiagrams", false, false),
      option(archimateOnly, setArchimateOnly, "page.archimateOnly", true, !includeDiagrams),
      option(looseArchimate, setLooseArchimate, "page.looseArchimate", true, !includeDiagrams)
    ),
    h(
      mui.Box,
      { sx: { mt: 2 } },
      h(
        mui.Button,
        { variant: "contained", onClick: run, disabled: busy },
        busy ? t("page.downloading") : t("page.download")
      )
    ),
    error && h(mui.Alert, { severity: "error", sx: { mt: 2 } }, error),
    report &&
      h(
        mui.Alert,
        { severity: "info", sx: { mt: 2 } },
        t("report.elements") + ": " + report.elements +
          " · " + t("report.relationships") + ": " + report.relationships +
          " · " + t("report.skipped") + ": " + report.skipped_cards +
          (report.unmapped_card_types.length
            ? " · " + t("report.unmappedCardTypes") + ": " +
              report.unmapped_card_types.join(", ")
            : "") +
          (report.unmapped_relation_types.length
            ? " · " + t("report.unmappedRelationTypes") + ": " +
              report.unmapped_relation_types.join(", ")
            : "") +
          (report.views
            ? " · " + t("report.views") + ": " + report.views.views +
              " (" + t("report.viewNodes") + ": " + report.views.nodes +
              ", " + t("report.viewConnections") + ": " + report.views.connections +
              ", " + t("report.viewLines") + ": " + report.views.lines +
              (report.views.loose_archimate
                ? ", " + t("report.looseArchimate") + ": " +
                  report.views.loose_archimate
                : "") + ")"
            : "")
      )
  );
}

// Menu label: follows the app language; the extension has no language picker
// of its own.
const routeLang = bundleLang(appLocale());

window.TurboEA.register(KEY, {
  key: KEY,
  sdkVersion: "1.48",
  routes: [
    {
      id: "archimate-export",
      path: "/ext/" + KEY + "/export",
      label: translate(BUNDLES[routeLang], "route.label"),
      icon: "account_tree",
      permission: "ext." + KEY + ".export",
      navGroup: "reports",
      component: ArchimateExportPage,
    },
  ],
});
