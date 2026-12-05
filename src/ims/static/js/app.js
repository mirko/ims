/* IMS frontend: shared helpers + one Alpine component per page.
 * No build step; Alpine.js provides the reactivity that backbone.stickit
 * used to, fetch() talks to the JSON API. */

"use strict";

const IMSUser = () => (window.IMS && window.IMS.user) || null;

function csrfToken() {
  return document.querySelector('meta[name="csrf-token"]').content;
}

async function api(path, opts = {}) {
  const headers = Object.assign({ Accept: "application/json" }, opts.headers);
  if (opts.body !== undefined && typeof opts.body !== "string") {
    opts.body = JSON.stringify(opts.body);
    headers["Content-Type"] = "application/json";
  }
  if (opts.method && opts.method !== "GET") {
    headers["X-CSRF-Token"] = csrfToken();
  }
  // Preview and issue run the invoice template renderer, which can be slow on
  // small hardware - the LaTeX/pdfTeX engine today, but another engine (e.g. a
  // web-based one) could take as long or longer. Show a blocking,
  // non-dismissable overlay for the duration so the user knows work is afoot.
  const rendering = path === "/api/invoices/preview" || path.endsWith("/issue");
  if (rendering) renderOverlay(true);
  try {
    const res = await fetch(path, Object.assign({}, opts, { headers, credentials: "same-origin" }));
    let data = null;
    try {
      data = await res.json();
    } catch (e) {
      /* empty body */
    }
    if (!res.ok) throw { status: res.status, data };
    return data;
  } finally {
    if (rendering) renderOverlay(false);
  }
}

/* Blocking overlay shown only while the server renders an invoice template
 * (any engine). */
function renderOverlay(show) {
  const el = document.getElementById("render-overlay");
  if (el) el.style.display = show ? "flex" : "none";
}

/* UI string lookup (bootstrap.i18n, server-resolved for the user's
 * interface language). Returns the key itself when missing - a visible
 * marker instead of a blank. {name}-style vars interpolate. */
/* Placeholder hint line for prose forms: the list comes from
 * refdata.placeholders (derived server-side from the substitution
 * code - the single source), annotations from optional
 * placeholder.<name> catalog keys, plus the shared formatting
 * sentence (and the preset pages' fallback note). */
function placeholdersHint(names, presetFallback = false) {
  const i18n = (window.IMS && IMS.i18n) || {};
  const list = (names || []).map((n) => {
    const note = i18n["placeholder." + n];
    return "::" + n + "::" + (note ? " (" + note + ")" : "");
  }).join(", ");
  const parts = [t("placeholders.frame", { list: list })];
  if (presetFallback) parts.push(t("placeholders.presets_fallback"));
  parts.push(t("placeholders.formatting"));
  return parts.join(" ");
}

/* Inline notice lines for placeholders that will print EMPTY on this
 * document: `texts` maps a field label to its text, `empty` maps each
 * placeholder without a value to its explanation key. Advisory only -
 * nothing is blocked; whether a gap in a sentence matters is the
 * author's call. */
function placeholderGaps(texts, empty) {
  const out = [];
  for (const [ph, key] of Object.entries(empty)) {
    const fields = Object.entries(texts)
      .filter(([, text]) => text && text.includes(ph)).map(([label]) => label);
    if (fields.length) out.push(t(key, { fields: fields.join(", ") }));
  }
  return out;
}

function t(key, vars) {
  let str = (window.IMS && IMS.i18n && IMS.i18n[key]) || key;
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      str = str.replaceAll("{" + k + "}", v);
    }
  }
  return str;
}

function uiLocale() {
  const u = IMSUser();
  return (u && u.locale_interface) ? u.locale_interface.replace("_", "-") : undefined;
}

function money(value) {
  const n = typeof value === "string" ? parseFloat(value) : value;
  if (n === null || n === undefined || isNaN(n)) return "";
  const u = IMSUser();
  try {
    return n.toLocaleString(uiLocale(), { style: "currency", currency: (u && u.currency) || "EUR" });
  } catch (e) {
    return n.toFixed(2);
  }
}

function fmtDate(value) {
  if (!value) return "";
  const s = String(value);
  // date-only values must not shift across timezones: new Date("YYYY-MM-DD")
  // parses as UTC midnight, which displays as the PREVIOUS day anywhere
  // west of Greenwich - fatal for business-year boundaries
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) {
    const [y, m, d] = s.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString(uiLocale());
  }
  return new Date(s).toLocaleDateString(uiLocale());
}

/* the day before an ISO date, as an ISO string (calendar-safe) */
function isoDayBefore(iso) {
  if (!iso) return "";
  const d = new Date(iso + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() - 1);
  return d.toISOString().slice(0, 10);
}

/* an ISO date shifted by n days (calendar-safe, UTC arithmetic) */
function isoAddDays(iso, days) {
  if (!iso) return "";
  const d = new Date(iso + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

function todayIso() {
  return new Date().toISOString().slice(0, 10);
}

function isoDay(value) {
  return value ? String(value).slice(0, 10) : "";
}

/* {status, data} -> {fields: {name: [msgs]}, message: str|null} */
function parseError(err) {
  const out = { fields: {}, message: null };
  if (!err || !err.status) {
    out.message = t("error.network");
  } else if (err.status === 422 && err.data && err.data.errors) {
    out.fields = err.data.errors;
    // Field errors are shown inline next to each field; the banner only
    // points the user there. Exception: marshmallow's schema-level keys
    // ("_schema"/"") have no inline slot - surface those in the banner so a
    // cross-field/global validation error is never silent. (Generic non-422
    // errors, e.g. a template compilation failure, arrive as err.data.error
    // and are handled below.)
    const FIELDLESS = ["_schema", ""];
    const orphan = FIELDLESS.flatMap((k) => err.data.errors[k] || []).filter(
      (m) => typeof m === "string",
    );
    out.message = orphan.length ? orphan.join(" ") : t("error.validation");
  } else if (err.data && err.data.evatr) {
    // BZSt eVatR answer without a verdict (malformed query, own id,
    // quota, service down): worded per category, nothing was stored
    out.message = t("vatcheck.refused." + err.data.evatr, { code: err.data.evatr_status || "" });
  } else if (err.data && err.data.error) {
    out.message = err.data.error;
  } else {
    out.message = "Server error (" + err.status + ")";
  }
  return out;
}

/* Chromium's built-in PDF viewer opens with a thumbnail side panel and
 * an unfitted zoom; these PDF open parameters (RFC 8118-style fragment)
 * hide the panel and fit the page width. Firefox's pdf.js ignores the
 * unknown ones and needs neither. No effect on non-PDF blobs. */
/* the navbar's "System" link, port-pair form ("8080,8443" = http,https):
   same scheme and host the browser is on, mapped port - so the link works
   for whatever name/address the user reached IMS by. IPv6 literals keep
   their brackets (WHATWG location.hostname serializes them). */
document.addEventListener("DOMContentLoaded", () => {
  const link = document.getElementById("system_link");
  if (!link || !link.dataset.ports) return;
  const [httpPort, httpsPort] = link.dataset.ports.split(",");
  const https = window.location.protocol === "https:";
  link.href = window.location.protocol + "//" + window.location.hostname
    + ":" + (https ? httpsPort : httpPort) + "/";
});

function pdfViewParams(mime) {
  return mime === "application/pdf" ? "#navpanes=0&view=FitH" : "";
}

function showDocument(title, base64, mime) {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: mime || "application/pdf" }));
  document.getElementById("modal_document_title").textContent = title;
  const frame = document.getElementById("modal_document_frame");
  if (frame.dataset.blobUrl) URL.revokeObjectURL(frame.dataset.blobUrl);
  frame.dataset.blobUrl = url;
  frame.src = url + pdfViewParams(mime || "application/pdf");
  bootstrap.Modal.getOrCreateInstance(document.getElementById("modal_document")).show();
}

function downloadDocument(filename, base64, mime) {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: mime || "application/pdf" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

function extensionFor(mime) {
  return { "application/pdf": "pdf", "text/plain": "txt" }[mime] || "bin";
}

/* month labels localized via Intl, as gen1 did; the sequence follows
   the BUSINESS year's window (stats.months), not necessarily Jan-Dec */
function monthLabels(months) {
  const seq = months || Array.from({ length: 12 }, (_, i) => i + 1);
  return seq.map((m) =>
    new Date(Date.UTC(2000, m - 1, 1)).toLocaleDateString(uiLocale(), { month: "short" })
  );
}

/* body text of a reminder preset, resolved for the client's entity
 * (gendered variant lists fall back to variant [0]) */
function reminderPresetBody(preset, entity) {
  const body = preset && (preset.strings || {}).body;
  if (Array.isArray(body)) return body[entity] || body[0] || "";
  return body || "";
}

/* the letter subject a reminder preset defines (the preset NAME is only
 * its catalog label); empty/absent falls through to the built-in
 * default at the call sites */
function reminderPresetSubject(preset) {
  return (preset && (preset.strings || {}).subject) || "";
}

/* BZSt eVatR verification state -> badge/tooltip; shared by the client
 * form (its own working state) and the invoice form (the selected
 * client's dump). */
function vatCheckBadgeFor(state) {
  const map = {
    verified: ["vatcheck.verified", "text-bg-success"],
    // id valid, but name/address not confirmed by the authority (C/D)
    valid: ["vatcheck.valid", "text-bg-info"],
    unverified: ["vatcheck.unverified", "text-bg-warning"],
    failed: ["vatcheck.failed", "text-bg-danger"],
  };
  if (!state || !map[state.status]) return { text: "", cls: "" };
  const [key, cls] = map[state.status];
  return { text: t(key, { date: state.at ? fmtDate(state.at) : "" }), cls };
}

function vatCheckTooltipFor(state) {
  const result = state && state.result;
  if (!result) return "";
  if (result.service === "uid-ch") return t("vatcheck.uid_ch_hint");
  const fields = [["ergFirmenname", "vatcheck.field.name"],
                  ["ergStrasse", "vatcheck.field.street"],
                  ["ergPlz", "vatcheck.field.zip"],
                  ["ergOrt", "vatcheck.field.city"]];
  return fields
    .filter(([k]) => result[k])
    .map(([k, label]) => t(label) + ": " + t("vatcheck.letter." + result[k]))
    .join(", ");
}

/* The ONE outbound network call around IMS - and it happens HERE, in
 * the browser, never on the server (which stays fully offline): on
 * button press the browser queries the BZSt directly (the API is
 * CORS-open: Access-Control-Allow-Origin *, verified 2026-07-13) and
 * hands the raw response to the IMS API, which validates its shape,
 * derives the verdict and archives it. HTTP error bodies (400/403)
 * carry an evatr-* status and count as responses; transport failures
 * throw - an unreachable BZSt is not a verdict. */
const EVATR_URL = "https://api.evatr.vies.bzst.de/app/v1/abfrage";

/* Which register can verify a VAT id - by prefix of its canonical form
 * (separators dropped, upper-cased; the server stores it that way):
 * "evatr" for EU member states except DE (BZSt eVatR confirms FOREIGN EU
 * ids only; Greece is "EL", Northern Ireland "XI"), "uid-ch" for Swiss
 * CHE + 9 digits (federal UID register), null otherwise (no button). */
const EVATR_PREFIXES = ["AT", "BE", "BG", "CY", "CZ", "DK", "EE", "EL", "ES",
  "FI", "FR", "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT",
  "RO", "SE", "SI", "SK", "XI"];

function canonicalVatId(value) {
  return String(value || "").replace(/[^0-9A-Za-z]/g, "").toUpperCase();
}

function vatCheckRoute(vatId) {
  const v = canonicalVatId(vatId);
  if (/^CHE\d{9}/.test(v)) return "uid-ch";
  if (EVATR_PREFIXES.includes(v.slice(0, 2))) return "evatr";
  return null;
}

/* Swiss ids: the federal UID register's public SOAP service (free, no
 * key, CORS-open - verified 2026-12-03). ValidateVatNumber answers one
 * boolean: active Swiss VAT number or not; a malformed number is a SOAP
 * fault. The register is due to be replaced from 2028 - this URL then. */
const UID_CH_URL = "https://www.uid-wse.admin.ch/V5.0/PublicServices.svc";
const UID_CH_NS = "http://www.uid.admin.ch/xmlns/uid-wse";

async function uidChQuery(vatId) {
  // the register wants "CHE" + 9 digits; the canonical form may carry a
  // MWST/TVA/IVA suffix, which it rejects as malformed (verified)
  const vatNumber = "CHE" + canonicalVatId(vatId).slice(3, 12);
  const envelope = '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
    + '<s:Body><ValidateVatNumber xmlns="' + UID_CH_NS + '">'
    + "<vatNumber>" + vatNumber + "</vatNumber>"
    + "</ValidateVatNumber></s:Body></s:Envelope>";
  let text;
  try {
    const res = await fetch(UID_CH_URL, {
      method: "POST",
      headers: {
        "Content-Type": "text/xml; charset=utf-8",
        SOAPAction: '"' + UID_CH_NS + '/IPublicServices/ValidateVatNumber"',
      },
      body: envelope,
    });
    text = await res.text();
  } catch (err) {
    const failure = new Error(t("vatcheck.unreachable_ch"));
    failure.evatr = true; // carries a user-facing message of its own
    throw failure;
  }
  const doc = new DOMParser().parseFromString(text, "text/xml");
  const result = doc.getElementsByTagNameNS(UID_CH_NS, "ValidateVatNumberResult")[0];
  if (result) {
    return { service: "uid-ch", vatNumber, result: result.textContent.trim() === "true" };
  }
  const fault = doc.getElementsByTagName("faultstring")[0];
  return { service: "uid-ch", vatNumber, fault: fault ? fault.textContent.trim() : "no answer" };
}

/* the answer to submit to /api/clients/{id}/vat-check for a client */
async function vatVerifyQuery(userVatId, client) {
  return vatCheckRoute(client.vat_id) === "uid-ch"
    ? uidChQuery(client.vat_id)
    : evatrQuery(userVatId, client);
}

async function evatrQuery(userVatId, client) {
  const payload = {
    anfragendeUstid: canonicalVatId(userVatId),
    angefragteUstid: canonicalVatId(client.vat_id),
    firmenname: client.name_full || "",
    strasse: ((client.street || "") + " " + (client.house_nr || "")).trim(),
    plz: client.zip_code || "",
    ort: client.city || "",
  };
  try {
    const res = await fetch(EVATR_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return await res.json();
  } catch (err) {
    const failure = new Error(t("vatcheck.unreachable"));
    failure.evatr = true; // carries a user-facing message of its own
    throw failure;
  }
}

/* Badge derivation - shared by list and detail. Returns ORDERED badges;
 * the first is the primary state. Mutually exclusive: paid/overdue/
 * outstanding; a cancelled invoice shows no collection state (nothing to
 * collect); cancellations carry the refund story instead. */
function stateBadges(inv) {
  const badges = [];
  if (inv.cancels) {
    badges.push({ text: t("badge.cancellation"), cls: "text-bg-danger" });
    // refund story: only when the ORIGINAL was actually paid
    if (inv.date_cleared) {
      badges.push({ text: t("badge.refunded"), cls: "text-bg-success" });
    } else if (inv.cancels.date_cleared) {
      badges.push({ text: t("badge.refund_pending"), cls: "text-bg-warning" });
    }
    return badges;
  }
  if (inv.cancelled) {
    badges.push({ text: t("badge.cancelled"), cls: "text-bg-danger" });
    if (inv.date_cleared) badges.push({ text: t("badge.paid"), cls: "text-bg-success" });
    return badges; // nothing to collect - no overdue/reminder noise
  }
  if (inv.date_cleared) {
    badges.push({ text: t("badge.paid"), cls: "text-bg-success" });
    return badges;
  }
  if (inv.date_due && isoDay(inv.date_due) < todayIso()) {
    badges.push({ text: t("badge.overdue"), cls: "text-bg-danger" });
  } else if (!inv.date_due && inv.remind_after && inv.remind_after <= todayIso()) {
    // no printed due date, but due immediately by law and past the
    // statutory 30-day default point - softer wording than "overdue"
    badges.push({ text: t("badge.due_since_issue"), cls: "text-bg-danger" });
  } else {
    badges.push({ text: t("badge.outstanding"), cls: "text-bg-warning" });
  }
  if (inv.notice_count) {
    badges.push({
      text: inv.notice_count + " " + (inv.notice_count === 1 ? t("badge.reminder_one") : t("badge.reminder_many"))
        + (inv.last_notice_name ? " - " + inv.last_notice_name : ""),
      cls: "text-bg-info",
    });
  }
  if (inv.remind_after === null) {
    badges.push({ text: t("badge.muted"), cls: "text-bg-secondary" });
  } else if (inv.remind_after > todayIso() && !inv.notice_count) {
    // "snoozed" only when deferred BEYOND the natural anchor (due date,
    // or issue+30 without one) - a fresh invoice waiting for its due
    // date is not snoozed, it is simply not due yet. And once reminders
    // exist, the automatic post-notice retreat is bookkeeping, not a
    // user decision - a "snoozed" badge right after creating a reminder
    // reads as if the user had snoozed it (the "N reminders" badge
    // carries the state instead)
    const anchor = inv.date_due
      || (inv.date_issued ? isoAddDays(isoDay(inv.date_issued), 30) : null);
    if (anchor && inv.remind_after > anchor) {
      badges.push({ text: t("badge.snoozed", {date: fmtDate(inv.remind_after)}), cls: "text-bg-secondary" });
    }
  }
  return badges;
}

document.addEventListener("alpine:init", () => {
  /* ---------------------------------------------------------- dashboard */
  Alpine.data("dashboardPage", () => ({
    user: IMSUser(),
    periodics: [],
    remindersDue: [],       // overdue/unpaid invoices with a live offer
    statsYear: null,        // business-year label of the revenue chart
    reminderPresets: [],
    proseDefaults: {},
    placeholders: {},
    pickedPreset: {},       // invoice id -> chosen reminder preset id
    error: null,
    busy: false,
    money,
    fmtDate,

    get newBusinessYear() {
      // a business year has rolled over since the last issued invoice; the
      // server computes the anchored boundary (gen1 compared calendar
      // years here, which is wrong for business years not starting Jan 1)
      const u = this.user;
      if (!u || !u.date_current_businessyear_start) return false;
      const last = u.last_invoice && u.last_invoice.date_issued;
      return !!last && isoDay(last) < u.date_current_businessyear_start;
    },

    async init() {
      try {
        const [stats, periodics, remindersDue, presets, refdata] = await Promise.all([
          api("/api/stats/monthly"),
          api("/api/periodics"),
          api("/api/invoices/reminders-due"),
          api("/api/text-presets"),
          api("/api/refdata"),
        ]);
        this.proseDefaults = refdata.prose_defaults || {};
        this.periodics = periodics;
        this.remindersDue = remindersDue;
        const language = (this.user && this.user.locale_invoices || "en")
          .replace("-", "_").split("_")[0];
        this.reminderPresets = presets.filter(
          (p) => p.reminder
            && p.language.replace("-", "_").split("_")[0] === language
        );
        this.statsYear = stats.year;
        this.renderChart(stats);
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    duePeriodics() {
      return this.periodics.filter((p) => p.date_issue);
    },

    /* --- overdue-payment cards --- */

    overdueDays(inv) {
      // from the printed due date, else from the statutory offer anchor
      const from = inv.date_due || inv.remind_after;
      if (!from) return 0;
      return Math.max(0, Math.round(
        (new Date(todayIso()) - new Date(from)) / 86400000));
    },

    _dropCard(id) {
      this.remindersDue = this.remindersDue.filter((x) => x.id !== id);
    },

    async createReminder(inv) {
      this.busy = true;
      this.error = null;
      try {
        const preset = this.reminderPresets.find(
          (p) => p.id === parseInt(this.pickedPreset[inv.id]));
        const entity = inv.client ? inv.client.entity : 0;
        await api("/api/invoices/" + inv.id + "/notices", {
          method: "POST",
          body: {
            // the preset's SUBJECT names the letter; the preset name is
            // its catalog label only
            name: reminderPresetSubject(preset)
              || this.proseDefaults.reminder_name || "Zahlungserinnerung",
            body: reminderPresetBody(preset, entity) || null,
          },
        });
        // offer retreats server-side; drop the card until it is due again
        this._dropCard(inv.id);
      } catch (err) {
        this.error = parseError(err).message;
      } finally {
        this.busy = false;
      }
    },

    async markPaid(inv) {
      this.busy = true;
      this.error = null;
      try {
        await api("/api/invoices/" + inv.id, {
          method: "PATCH", body: { date_cleared: todayIso() },
        });
        this._dropCard(inv.id);
      } catch (err) {
        this.error = parseError(err).message;
      } finally {
        this.busy = false;
      }
    },

    async remindLater(inv, days) {
      // days === null -> mute ("never"); otherwise snooze
      this.busy = true;
      this.error = null;
      try {
        await api("/api/invoices/" + inv.id, {
          method: "PATCH",
          body: { remind_after: days === null ? null : isoAddDays(todayIso(), days) },
        });
        this._dropCard(inv.id);
      } catch (err) {
        this.error = parseError(err).message;
      } finally {
        this.busy = false;
      }
    },

    renderChart(stats) {
      new Chart(document.getElementById("revenue_chart"), {
        type: "line",
        data: {
          labels: monthLabels(stats.months),
          datasets: [
            {
              label: "Issued (net)",
              data: stats.issued,
              borderColor: "rgba(150,60,20,0.8)",
              backgroundColor: "rgba(150,60,20,0.3)",
              fill: true,
            },
            {
              label: "Paid (net)",
              data: stats.cleared,
              borderColor: "rgba(0,160,0,0.8)",
              backgroundColor: "rgba(0,160,0,0.3)",
              fill: true,
            },
          ],
        },
        options: { scales: { y: { beginAtZero: true } } },
      });
    },

    _previewPayload(p) {
      const t = p.template;
      return {
        client_id: t.client_id,
        template_id: t.template_id,
        vat_treatment: t.vat_treatment || "standard",
        amount: t.amount,
        vat_perc: t.vat_perc,
        salutation: t.salutation,
        body: t.body,
        footer: t.footer,
        valediction: t.valediction,
        signature: t.signature,
        date_issued: new Date().toISOString().slice(0, 10),
        date_service_start: p.date_service_start,
        date_service_end: p.date_service_end,
        items: [],
      };
    },

    async preview(p) {
      this.busy = true;
      this.error = null;
      try {
        const res = await api("/api/invoices/preview", { method: "POST", body: this._previewPayload(p) });
        showDocument(t("common.preview") + ": " + (p.name || ""), res.final, res.output_mime);
      } catch (err) {
        this.error = parseError(err).message;
      } finally {
        this.busy = false;
      }
    },

    async issue(p) {
      if (!confirm(t("confirm.issue_periodic"))) return;
      this.busy = true;
      this.error = null;
      try {
        const res = await api("/api/periodics/" + p.id + "/issue", { method: "POST" });
        window.location.href = "/invoices/" + res.invoice.id;
      } catch (err) {
        this.error = parseError(err).message;
        this.busy = false;
      }
    },
  }));

  /* ------------------------------------------------------- invoice list */
  Alpine.data("invoicesPage", () => ({
    year: null,
    hasPrev: false,
    hasNext: false,
    invoices: [],
    drafts: [],
    // year-membership criteria (OR-combined server-side); all on = the
    // full picture of everything touching the year
    match: {created: true, issued: true, service: true, paid: true, unpaid: true},
    error: null,
    loaded: false,
    money,
    fmtDate,

    draftSlug(d) {
      const parts = [fmtDate(d.date_created)];
      if (d.client) parts.push(d.client.name_full);
      if (d.date_service_start) {
        const period = d.date_service_end && d.date_service_end !== d.date_service_start
          ? fmtDate(d.date_service_start) + " - " + fmtDate(d.date_service_end)
          : fmtDate(d.date_service_start);
        parts.push(period);
      }
      if (d.amount) parts.push(money(d.amount));
      return parts.join(" \u00b7 ");
    },

    async removeDraft(d) {
      if (!confirm(t("confirm.delete_draft"))) return;
      try {
        await api("/api/invoices/" + d.id, { method: "DELETE" });
        this.drafts = this.drafts.filter((x) => x.id !== d.id);
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    async init() {
      const params = new URLSearchParams(window.location.search);
      await this.load(params.get("year") || "current");
    },

    matchQuery() {
      const active = Object.keys(this.match).filter((k) => this.match[k]);
      return active.length && active.length < 5 ? "&match=" + active.join(",") : "";
    },
    async load(year) {
      this.error = null;
      if (!Object.values(this.match).some(Boolean)) {
        // nothing selected selects nothing - an empty list, not an error
        this.invoices = [];
        return;
      }
      try {
        const res = await api("/api/invoices?year=" + encodeURIComponent(year)
          + this.matchQuery());
        this.year = res.year;
        this.hasPrev = res.has_prev;
        this.hasNext = res.has_next;
        this.invoices = res.invoices;
        this.drafts = await api("/api/invoices/drafts");
        this.loaded = true;
        history.replaceState(null, "", "/invoices?year=" + res.year);
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    stateBadge(inv) {
      return stateBadges(inv)[0];
    },
    stateBadges,
  }));

  /* ----------------------------------------------------- invoice detail */
  // treatment labels live in the ui catalog (vat_treatment.long.*)

  Alpine.data("invoiceDetailPage", (invoiceId) => ({
    inv: null,
    user: null,
    error: null,
    errors: {},
    busy: false,
    clearDate: new Date().toISOString().slice(0, 10),
    reminderPresets: [],
    proseDefaults: {},
    placeholders: {},
    composing: false,  // inline reminder composer open?
    editingNote: false,
    noteDraft: "",
    // reminder composer working state
    notice: { name: "", presetId: "", body: "" },
    // send-by-e-mail dialog
    email: { to: "", subject: "", body: "" },
    // attachment choice (e-invoices only; plain invoices have one part)
    emailAttach: { document: true, xml: true },
    emailBusy: false,
    emailResult: null,
    money,
    fmtDate,
    isoDay,
    stateBadges,

    async init() {
      try {
        let presets, refdata;
        [this.inv, this.user, presets, refdata] = await Promise.all([
          api("/api/invoices/" + invoiceId),
          api("/api/user"),
          api("/api/text-presets"),
          api("/api/refdata"),
        ]);
        this.proseDefaults = refdata.prose_defaults || {};
        this.placeholders = refdata.placeholders || {};
        const language = (this.user.locale_invoices || "en").replace("-", "_").split("_")[0];
        this.reminderPresets = presets.filter(
          (p) => p.reminder
            && p.language.replace("-", "_").split("_")[0] === language
        );
      } catch (err) {
        this.error = parseError(err).message;
        return;
      }
      // the iframe lives inside <template x-if="inv">, which Alpine only
      // renders AFTER this tick - $refs.docframe does not exist yet here
      await this.$nextTick();
      try {
        this.renderDocument();
      } catch (err) {
        this.error = "Could not display the document: " + err.message;
      }
    },

    renderDocument() {
      if (!this.inv || !this.inv.final || !this.$refs.docframe) return;
      const mime = this.inv.template ? this.inv.template.output_mime : "application/pdf";
      const bytes = Uint8Array.from(atob(this.inv.final), (c) => c.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
      this.$refs.docframe.src = url + pdfViewParams(mime);
    },

    printDocument() {
      // the blob URL shares the page's origin, so the embedded viewer's
      // print dialog is directly reachable; if a browser refuses, fall
      // back to a fresh tab where the user prints manually
      try {
        const frame = this.$refs.docframe.contentWindow;
        frame.focus();
        frame.print();
      } catch (err) {
        window.open(this.$refs.docframe.src, "_blank");
      }
    },

    /* -------- payment reminders -------- */

    // the offer: unpaid, not a cancellation, not cancelled, and the
    // (possibly snoozed) remind_after has arrived. NULL = muted.
    get reminderDue() {
      const inv = this.inv;
      return !!(inv && !inv.draft && !inv.cancels && !inv.cancelled
        && !inv.date_cleared && inv.remind_after
        && inv.remind_after <= todayIso());
    },
    get reminderPossible() {
      const inv = this.inv;
      return !!(inv && !inv.draft && !inv.cancels && !inv.cancelled
        && !inv.date_cleared);
    },
    // the business fact "actually overdue": past the printed due date,
    // or - without one - past the statutory default point (issue + 30
    // days, mirroring services/reminders.recompute_remind_after and the
    // overdue badge). Deliberately NOT remind_after: snoozes and issued
    // notices push that forward while the invoice stays overdue, and
    // manual escalation (1. -> 2. Mahnung) must remain possible.
    get invoiceOverdue() {
      if (!this.reminderPossible) return false;
      const inv = this.inv;
      if (inv.date_due) return isoDay(inv.date_due) < todayIso();
      return isoAddDays(isoDay(inv.date_issued), 30) <= todayIso();
    },

    _defaultNoticeText() {
      // the same baseline the server would apply to an empty body - shown
      // here so it is VISIBLE and editable, like the invoice form's
      // prefilled prose. No deadline anywhere: once overdue, payment is
      // expected immediately. Without a due date the variant that names
      // the invoice date instead (same choice as the server's fallback).
      const d = this.proseDefaults;
      return (this.inv.date_due ? d.reminder_body
        : d.reminder_body_no_due || d.reminder_body) || "";
    },

    openReminderForm() {
      this.errors = {};
      this.notice = {
        editingId: null,
        name: this.proseDefaults.reminder_name || "Zahlungserinnerung",
        presetId: "",
        body: this._defaultNoticeText(),
      };
      this.composing = true;  // inline form, no popup
    },

    // re-author an existing notice: the stored letter has no source, so
    // the text starts from the defaults/preset again - only the name
    // carries over
    editNotice(n) {
      this.errors = {};
      this.notice = {
        editingId: n.id,
        name: n.name,
        presetId: "",
        body: this._defaultNoticeText(),
      };
      this.composing = true;
    },

    // only the most recent notice may go (later letters freeze the
    // history they reference); same-timestamp peers are all deletable
    noticeDeletable(n) {
      return !this.inv.payment_notices.some(
        (x) => x.date_created > n.date_created);
    },

    async deleteNotice(n) {
      if (!confirm(t("confirm.delete_notice", {name: n.name}))) return;
      this.busy = true;
      try {
        await api("/api/payment-notices/" + n.id, { method: "DELETE" });
        // the composer may be re-authoring exactly this notice - a form
        // editing a deleted record must not stay open
        if (this.notice.editingId === n.id) this.composing = false;
        this.inv = await api("/api/invoices/" + this.inv.id);
      } catch (err) {
        this.error = parseError(err).message;
      } finally {
        this.busy = false;
      }
    },

    // choosing a preset prefills name (= escalation label) and body;
    // both stay editable - the preset is consumed at selection
    applyReminderPreset() {
      const p = this.reminderPresets.find((x) => x.id === parseInt(this.notice.presetId));
      if (!p) {
        // back to "none": restore the built-in wording
        this.notice.name = this.proseDefaults.reminder_name || "Zahlungserinnerung";
        this.notice.body = this._defaultNoticeText();
        return;
      }
      // the preset's SUBJECT (not its catalog name) prefills the printed
      // subject; absent/empty falls through to the built-in wording -
      // the composer must SHOW what will print, not an empty field
      this.notice.name = reminderPresetSubject(p)
        || this.proseDefaults.reminder_name || "Zahlungserinnerung";
      this.notice.body = reminderPresetBody(
        p, this.inv.client ? this.inv.client.entity : 0)
        || this._defaultNoticeText();
    },

    async createNotice() {
      this.busy = true;
      this.errors = {};
      try {
        const payload = { name: this.notice.name, body: this.notice.body || null };
        if (this.notice.editingId) {
          await api("/api/payment-notices/" + this.notice.editingId, {
            method: "PUT", body: payload,
          });
        } else {
          await api("/api/invoices/" + this.inv.id + "/notices", {
            method: "POST", body: payload,
          });
        }
        this.composing = false;
        this.inv = await api("/api/invoices/" + this.inv.id);
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = parsed.message;
      } finally {
        this.busy = false;
      }
    },

    phHint() {
      return placeholdersHint(this.placeholders.reminder);
    },

    // the composer's body may use ::date_due:: (own presets, hand edits)
    // on an invoice without one - it would print empty
    get noticeGaps() {
      const empty = {};
      if (!this.inv.date_due) empty["::date_due::"] = "placeholder.empty_date_due";
      // the chased invoice's frozen e-invoice references
      if (!this.inv.buyer_reference) empty["::buyer_reference::"] = "placeholder.empty_buyer_reference";
      if (!this.inv.order_reference) empty["::order_reference::"] = "placeholder.empty_order_reference";
      return placeholderGaps({ [t("prose.body_short")]: this.notice.body }, empty);
    },

    async openEmail() {
      this.emailResult = null;
      this.emailAttach = { document: true, xml: true };
      try {
        // the pre-filled draft: recipient + localized/overridden subject
        // and body with placeholders resolved
        this.email = await api("/api/invoices/" + this.inv.id + "/email");
      } catch (err) {
        this.error = parseError(err).message;
        return;
      }
      bootstrap.Modal.getOrCreateInstance(
        document.getElementById("modal_email")
      ).show();
    },

    // the parts to send, in the API's terms ("document" = for
    // e-invoices the hybrid PDF); plain invoices: the document
    get emailAttachments() {
      if (!this.inv.has_einvoice) return ["document"];
      return ["document", "xml"].filter((k) => this.emailAttach[k]);
    },

    async sendEmail() {
      this.emailBusy = true;
      this.emailResult = null;
      try {
        await api("/api/invoices/" + this.inv.id + "/email", {
          method: "POST",
          body: { to: this.email.to, subject: this.email.subject, body: this.email.body,
                  attachments: this.emailAttachments },
        });
        bootstrap.Modal.getOrCreateInstance(
          document.getElementById("modal_email")
        ).hide();
      } catch (err) {
        this.emailResult = { ok: false, message: parseError(err).message };
      } finally {
        this.emailBusy = false;
      }
    },

    async snoozeReminder(days) {
      // days === null -> mute; 0 -> offer again now (un-mute)
      const value = days === null ? null : isoAddDays(todayIso(), days);
      try {
        this.inv = await api("/api/invoices/" + this.inv.id, {
          method: "PATCH", body: { remind_after: value },
        });
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    async viewNotice(n) {
      // the shared document overlay (same one previews use)
      try {
        const full = await api("/api/payment-notices/" + n.id);
        showDocument(n.name, full.final, full.output_mime);
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    async downloadNotice(n) {
      try {
        const full = await api("/api/payment-notices/" + n.id);
        downloadDocument(
          (this.inv.number || "invoice") + "-" + n.name + "." + extensionFor(full.output_mime),
          full.final, full.output_mime
        );
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    /* a cancellation is refundable only once the ORIGINAL was paid */
    get refundBlocked() {
      return !!(this.inv && this.inv.cancels && !this.inv.cancels.date_cleared);
    },

    get isLast() {
      return this.user && this.user.deletable_invoice && this.inv && this.user.deletable_invoice.id === this.inv.id;
    },

    get treatmentLabel() {
      if (!this.inv || this.inv.vat_treatment === "standard") return "";
      const key = "vat_treatment.long." + this.inv.vat_treatment;
      const label = t(key);
      return label === key ? "" : label;
    },

    get vatLines() {
      if (!this.inv || !this.inv.vat_abs) return [];
      if (typeof this.inv.vat_abs === "string") {
        return [{ perc: this.inv.vat_perc, abs: this.inv.vat_abs }];
      }
      return Object.entries(this.inv.vat_abs).map(([perc, abs]) => ({ perc, abs }));
    },

    download() {
      const mime = this.inv.template ? this.inv.template.output_mime : "application/pdf";
      downloadDocument("invoice-" + (this.inv.number || this.inv.id) + "." + extensionFor(mime), this.inv.final, mime);
    },

    async _do(action) {
      this.busy = true;
      this.error = null;
      this.errors = {};
      try {
        await action();
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = parsed.message;
      } finally {
        this.busy = false;
      }
    },

    editNote() {
      this.noteDraft = this.inv.comment || "";
      this.editingNote = true;
    },

    saveNote() {
      // an all-whitespace note is "no note": store null, not " "
      return this._do(async () => {
        this.inv = await api("/api/invoices/" + this.inv.id, {
          method: "PATCH",
          body: { comment: this.noteDraft.trim() ? this.noteDraft : null },
        });
        this.editingNote = false;
      });
    },

    markPaid() {
      return this._do(async () => {
        this.inv = await api("/api/invoices/" + this.inv.id, {
          method: "PATCH",
          body: { date_cleared: this.clearDate },
        });
      });
    },

    unmarkPaid() {
      return this._do(async () => {
        this.inv = await api("/api/invoices/" + this.inv.id, {
          method: "PATCH",
          body: { date_cleared: null },
        });
      });
    },

    cancel() {
      // the cancellation form is the confirmation: prose editable there,
      // everything else locked; submitting it issues the cancellation
      window.location.href = "/invoices/new?cancels=" + this.inv.id;
    },

    remove() {
      if (!confirm(t("confirm.delete_invoice"))) return;
      return this._do(async () => {
        await api("/api/invoices/" + this.inv.id, { method: "DELETE" });
        window.location.href = "/invoices";
      });
    },
  }));

  /* ------------------------------------------------------- invoice form */
  Alpine.data("invoiceFormPage", (fromId, draftId, cancelsId, editId) => ({
    draftId, // editing an existing draft when set
    cancelsId, // cancellation mode: prose-only, everything else locked
    editId, // edit-last mode: re-issue an ISSUED invoice under its number
    original: null, // the invoice being cancelled or re-issued
    periodicName: null, // set when the draft is a periodic's template
    user: IMSUser(),
    clients: [],
    templates: [],
    treatments: [],
    textPresets: [], // presets matching the invoice locale's language
    units: [], // UN/ECE Rec 20 unit codes (refdata; e-invoice BT-130)
    presetId: "", // selected text preset ("" = built-in l10n defaults)
    proseDefaults: {}, // l10n baseline (weakest prefill layer)
    inv: {
      client_id: "",
      template_id: "",
      date_issued: new Date().toISOString().slice(0, 10),
      date_due: "",
      date_service_start: new Date().toISOString().slice(0, 10),
      date_service_end: new Date().toISOString().slice(0, 10),
      salutation: "",
      body: "",
      footer: "",
      valediction: "",
      payment_terms: "",
      signature: "",
      comment: "",
      amount_desc: "",
      // e-invoice references (BT-10 / BT-13), see the form's fields
      buyer_reference: "",
      order_reference: "",
      vat_perc: "",
      items: [],
      amount: "",
    },
    treatment: "standard", // VAT treatment (see refdata.VAT_TREATMENTS)
    // per-item quantities (all-or-nothing): entered amounts become unit
    // prices, line totals derive as qty x each
    quantitiesEnabled: false,
    itemPresets: [], // matching the invoice locale's language
    placeholders: {}, // refdata.placeholders (hint lists per pipeline)
    // column captions {quantity, desc, amount}; all empty = no header row.
    // Identical captions form one item "type" - presets are offered only
    // when their captions match these (or either side is untyped)
    itemHeaders: { quantity: "", desc: "" },
    dueEnabled: true, // false = issue this invoice without any due date
    dueTouched: false, // manual due-date edits survive date_issued changes
    vatIncl: false, // false: entered amounts are net, true: gross
    autoFilled: {}, // field -> last auto-filled value (so manual edits survive)
    // field -> the default computed on the previous pass, applied or not:
    // a hand-edited field is only worth a "replace?" question when its
    // default actually CHANGED since then
    lastDefault: {},
    // per-field opt-out: a deselected prose field stays empty (submitted
    // as "" = deliberately none) and is skipped by the prefill chain
    proseEnabled: {salutation: true, body: true, footer: true,
                   valediction: true, payment_terms: true, signature: true},
    // one-sum line name (amount_desc): optional via its checkbox like the
    // prose fields, but forced on when e-invoicing is enabled (the XML
    // needs a named line; see issuing._check_einvoice_requirements)
    amountDescEnabled: true,
    pendingPrefill: null, // {field: newValue} conflicts awaiting the user's call
    keepDraft: false, // set by issue(): issue a copy, leave the draft as stored
    loading: true, // suppress the conflict dialog while init populates fields
    errors: {},
    error: null,
    busy: false,
    showNewClient: false,
    money,

    async init() {
      try {
        const [refdata, clients, presets, itemPresets] = await Promise.all([
          api("/api/refdata"), api("/api/clients"), api("/api/text-presets"),
          api("/api/item-presets"),
        ]);
        this.templates = refdata.invoice_templates;
        this.treatments = refdata.vat_treatments;
        this.placeholders = refdata.placeholders || {};
        this.proseDefaults = refdata.prose_defaults || {};
        this.units = refdata.units || [];
        // language-specific presets: offer only those matching the
        // invoice locale (matched by language part, like the l10n chain)
        const language = (this.user.locale_invoices || "en").replace("-", "_").split("_")[0];
        this.textPresets = presets.filter(
          (p) => !p.reminder
            && p.language.replace("-", "_").split("_")[0] === language
        );
        this.itemPresets = itemPresets.filter(
          (p) => p.language.replace("-", "_").split("_")[0] === language
        );
        const defaultPreset = (this.user.defaults || {}).text_preset_id;
        if (defaultPreset && this.textPresets.some((p) => p.id === defaultPreset)) {
          this.presetId = defaultPreset;
        }
        this.clients = clients;
      } catch (err) {
        this.error = parseError(err).message;
        return;
      }
      this.treatment = this.user.vats_id ? "standard" : "small_business";
      const defaults = this.user.defaults || {};
      if (defaults.template_id) this.inv.template_id = defaults.template_id;
      if (this.cancelsId) {
        try {
          const src = await api("/api/invoices/" + this.cancelsId);
          this.original = src;
          Object.assign(this.inv, {
            client_id: src.client_id,
            template_id: src.template_id,
            date_issued: this.inv.date_issued, // cancellation is issued today
            // routed like the original by default, editable
            buyer_reference: src.buyer_reference || "",
            order_reference: src.order_reference || "",
            date_service_start: isoDay(src.date_service_start),
            date_service_end: isoDay(src.date_service_end),
            vat_perc: src.vat_perc ? String(parseFloat(src.vat_perc)) : "",
            amount: src.items.length ? "" : src.amount,
            items: src.items.map((i) => ({ _uid: ++this._itemUid, desc: i.desc, amount: i.amount, quantity: i.quantity ? String(parseFloat(i.quantity)) : "", unit: i.unit || "", vat_perc: i.vat_perc ? String(parseFloat(i.vat_perc)) : "" })),
          });
          this.treatment = src.vat_treatment || "standard";
          this.quantitiesEnabled = src.items.some((i) => !!i.quantity);
          this.itemHeaders = Object.assign(
            { quantity: "", desc: "" }, src.item_headers || {}
          );
          this.dueEnabled = false; // cancellations carry no due date
          for (const f of Object.keys(this.proseEnabled)) {
            this.proseEnabled[f] = false;
            this.inv[f] = "";
          }
          this.amountDescEnabled = false;
        } catch (err) {
          this.error = parseError(err).message;
        }
      } else if (this.editId) {
        // edit-last: load the ISSUED invoice as-is (prose already
        // substituted at issue - re-substitution is a no-op unless the
        // user re-introduces placeholders)
        try {
          const src = await api("/api/invoices/" + this.editId);
          this.original = src;
          Object.assign(this.inv, {
            client_id: src.client_id,
            template_id: src.template_id,
            salutation: src.salutation || "",
            body: src.body || "",
            footer: src.footer || "",
            valediction: src.valediction || "",
            payment_terms: src.payment_terms || "",
            signature: src.signature || "",
            comment: src.comment || "",
            amount_desc: src.amount_desc || "",
            buyer_reference: src.buyer_reference || "",
            order_reference: src.order_reference || "",
            vat_perc: src.vat_perc ? String(parseFloat(src.vat_perc)) : "",
            amount: src.items.length ? "" : src.amount,
            date_issued: isoDay(src.date_issued),
            date_service_start: isoDay(src.date_service_start),
            date_service_end: isoDay(src.date_service_end),
            date_due: src.date_due ? isoDay(src.date_due) : "",
            items: src.items.map((i) => ({ _uid: ++this._itemUid, desc: i.desc, amount: i.amount, quantity: i.quantity ? String(parseFloat(i.quantity)) : "", unit: i.unit || "", vat_perc: i.vat_perc ? String(parseFloat(i.vat_perc)) : "" })),
          });
          this.treatment = src.vat_treatment || "standard";
          this.quantitiesEnabled = src.items.some((i) => !!i.quantity);
          this.itemHeaders = Object.assign(
            { quantity: "", desc: "" }, src.item_headers || {}
          );
          this.dueEnabled = !!src.date_due;
          this.dueTouched = true; // keep the issued due date as loaded
          for (const f of Object.keys(this.proseEnabled)) {
            this.proseEnabled[f] = !!this.inv[f];
          }
          this.amountDescEnabled = !!this.inv.amount_desc;
        } catch (err) {
          this.error = parseError(err).message;
        }
      } else if (this.draftId) {
        try {
          const src = await api("/api/invoices/" + this.draftId);
          Object.assign(this.inv, {
            client_id: src.client_id || "",
            template_id: src.template_id || "",
            salutation: src.salutation || "",
            body: src.body || "",
            footer: src.footer || "",
            valediction: src.valediction || "",
            payment_terms: src.payment_terms || "",
            signature: src.signature || "",
            comment: src.comment || "",
            amount_desc: src.amount_desc || "",
            buyer_reference: src.buyer_reference || "",
            order_reference: src.order_reference || "",
            vat_perc: src.vat_perc ? String(parseFloat(src.vat_perc)) : "",
            amount: src.items.length ? "" : (src.amount || ""),
            // the issue date is chosen when ISSUING (defaults to today);
            // a draft's stored date only records its last save
            date_issued: this.inv.date_issued,
            date_service_start: isoDay(src.date_service_start) || this.inv.date_service_start,
            date_service_end: isoDay(src.date_service_end) || this.inv.date_service_end,
            // NOT the stored due date (nor its on/off): like the issue
            // date it is decided afresh - see the Zahlungsziel prefill
            // below (intended behaviour, DECISIONS 2026-12-05)
            items: src.items.map((i) => ({ _uid: ++this._itemUid, desc: i.desc, amount: i.amount, quantity: i.quantity ? String(parseFloat(i.quantity)) : "", unit: i.unit || "", vat_perc: i.vat_perc ? String(parseFloat(i.vat_perc)) : "" })),
          });
          this.treatment = src.vat_treatment || "standard";
          this.quantitiesEnabled = src.items.some((i) => !!i.quantity);
          this.itemHeaders = Object.assign(
            { quantity: "", desc: "" }, src.item_headers || {}
          );
          this.periodicName = src.periodic_name || null;
          for (const f of Object.keys(this.proseEnabled)) {
            this.proseEnabled[f] = !!this.inv[f];
          }
          this.amountDescEnabled = !!this.inv.amount_desc;
        } catch (err) {
          this.error = parseError(err).message;
        }
      } else if (fromId) {
        try {
          const src = await api("/api/invoices/" + fromId);
          Object.assign(this.inv, {
            client_id: src.client_id,
            template_id: src.template_id,
            salutation: src.salutation || "",
            body: src.body || "",
            footer: src.footer || "",
            valediction: src.valediction || "",
            payment_terms: src.payment_terms || "",
            signature: src.signature || "",
            amount_desc: src.amount_desc || "",
            // copied like every other field (a framework order spans
            // many invoices; the fields are visible and editable)
            buyer_reference: src.buyer_reference || "",
            order_reference: src.order_reference || "",
            vat_perc: src.vat_perc ? String(parseFloat(src.vat_perc)) : "",
            amount: src.items.length ? "" : src.amount,
            date_service_start: isoDay(src.date_service_start),
            date_service_end: isoDay(src.date_service_end),
            items: src.items.map((i) => ({ _uid: ++this._itemUid, desc: i.desc, amount: i.amount, quantity: i.quantity ? String(parseFloat(i.quantity)) : "", unit: i.unit || "", vat_perc: i.vat_perc ? String(parseFloat(i.vat_perc)) : "" })),
          });
          this.treatment = src.vat_treatment || "standard";
          this.quantitiesEnabled = src.items.some((i) => !!i.quantity);
          this.itemHeaders = Object.assign(
            { quantity: "", desc: "" }, src.item_headers || {}
          );
          // mirror the edit/draft branches: a prose field deliberately
          // left empty on the source arrives DESELECTED - otherwise the
          // prefill chain re-enables it and fills in defaults (and a
          // one-sum line name would silently vanish; the internal note
          // is deliberately NOT inherited, like for cancellations)
          for (const f of Object.keys(this.proseEnabled)) {
            this.proseEnabled[f] = !!this.inv[f];
          }
          this.amountDescEnabled = !!this.inv.amount_desc;
        } catch (err) {
          this.error = parseError(err).message;
        }
      }
      // Zahlungsziel: prefill from the profile defaults, follow the issue
      // date until the user edits the due date manually. Edit-last keeps
      // the ISSUED due-date decision as loaded instead. Drafts (and "edit
      // as new") get the fresh prefill too - on/off from the profile, the
      // date from today's issue date - whatever the draft stored: a draft
      // is issued later, and a due date saved with it would be stale.
      // Intended (user decision 2026-12-05), not a lost setting.
      if (!this.editId) {
        this.dueEnabled = this.user.default_due_notice !== false;
        if (this.dueEnabled) {
          this.inv.date_due = isoAddDays(this.inv.date_issued, this.paymentDays);
        }
      }
      this.$watch("inv.date_issued", (value) => {
        if (this.dueEnabled && !this.dueTouched && value) {
          this.inv.date_due = isoAddDays(value, this.paymentDays);
        }
      });
      this.$watch("dueEnabled", (enabled) => {
        if (!enabled) {
          this.inv.date_due = "";
        } else if (!this.inv.date_due) {
          this.inv.date_due = isoAddDays(this.inv.date_issued, this.paymentDays);
          this.dueTouched = false;
        }
      });
      // buyer reference: the client's default where the invoice has none
      // of its own (new invoices, drafts that inherit, cancellations of
      // plain originals) - and REPLACED on a client switch without asking:
      // a reference typed for one client is practically never right for
      // another, and a wrong Leitweg-ID is rejected by the portals.
      // Clients without a default get "-" (e-invoicing only): XRechnung
      // demands a non-empty BT-10 (BR-DE-15), B2B buyers often have no
      // reference, and a missing BT-10 is irrelevant for VAT (BMF
      // 15.10.2025, Rn. 35a) - the user may still type a real one
      if (!this.inv.buyer_reference && this.client) {
        this.inv.buyer_reference = this.defaultBuyerReference;
      }
      this.$watch("inv.client_id", () => {
        this.inv.buyer_reference = this.defaultBuyerReference;
      });
      this.$watch("inv.client_id", () => this.fillDefaults());
      // NO template_id watcher: the invoice template does not feed the
      // prose prefill chain (fillDefaults reads client, vat-incl
      // default, the TEXT preset, the l10n baseline, items, dueEnabled -
      // never template_id), so recomputing on a template switch only
      // surfaced spurious "replace edited fields?" conflicts
      this.$watch("presetId", () => this.fillDefaults(true));
      this.$watch("dueEnabled", () => this.fillDefaults());
      // the body baseline has a lump-sum variant (see fillDefaults);
      // opening/emptying the item table swaps it like dueEnabled does
      // for the payment line. ONLY body: item changes must not surface
      // conflicts for (or reset) anything else
      this.$watch("inv.items.length", () => this.fillDefaults(false, ["body"]));
      // an EMPTIED table is untyped again (presetMatchesType already says
      // so) - the captions a removed preset row brought must go with it,
      // or the next free-text row inherits e.g. "Länge / m"
      this.$watch("inv.items.length", (n, was) => {
        if (n === 0 && was > 0) this.itemHeaders = { quantity: "", desc: "" };
      });
      // a with-VAT treatment needs a rate; default to the scheme's
      // standard rate (first in the scheme) instead of "none"
      this.$watch("treatment", () => this.syncVatRate());
      this.syncVatRate();
      this.$watch("treatment", () => {
        if (!this.withVat) {
          // clear the rates BEFORE flipping the entry mode: under a
          // no-VAT treatment the agreed price IS the final price, so
          // typed amounts must keep their face value (no gross->net
          // conversion on a treatment switch)
          this.inv.vat_perc = "";
          this.inv.items.forEach((item) => (item.vat_perc = ""));
          this.vatIncl = false;
        }
        // a template that cannot render the treatment must not stay selected
        if (this.inv.template_id && !this.templatesForTreatment.some((t) => t.id === this.inv.template_id)) {
          this.inv.template_id = "";
        }
      });
      // The entry mode is an INTERPRETATION of the typed numbers. When it
      // flips (manually, or via fillDefaults when a private client is
      // selected, or after prefilling stored net amounts in edit-as-new),
      // the typed values must be converted so their economic (net) value
      // is preserved - gen1 did the same through its display bindings.
      // Reinterpreting the same digits as gross instead of net would
      // silently change what the client is charged.
      this.$watch("vatIncl", (incl, was) => {
        if (incl !== was) this.convertEnteredAmounts(incl);
      });
      this.$watch("inv.date_service_start", (v) => {
        if (v && (!this.inv.date_service_end || this.inv.date_service_end < v)) {
          this.inv.date_service_end = v;
        }
      });
      // the initial pass counts as "preset chosen" so a default preset's
      // deselects apply on a fresh form
      this.fillDefaults(true);
      // init is done populating: from here, prefill conflicts on
      // manually edited fields surface the dialog instead of silence
      this.loading = false;
      // unsaved-changes guard: the baseline is taken AFTER the watchers
      // init triggered have settled (they run asynchronously - e.g. the
      // vatIncl conversion), so an untouched form never counts as dirty.
      // Every navigation is a full page load, so beforeunload covers
      // links, back button and closing the tab alike.
      setTimeout(() => { this._baseline = this._snapshot(); }, 0);
      window.addEventListener("beforeunload", (event) => {
        if (this._leaving || !this.dirty) return;
        event.preventDefault();
        event.returnValue = "";  // older browsers need a value set
      });
    },

    _baseline: null,
    _leaving: false,
    _snapshot() {
      return JSON.stringify([this.payload(), this.presetId]);
    },
    get dirty() {
      return this._baseline !== null && this._snapshot() !== this._baseline;
    },
    /* a navigation the form itself initiates after a successful save /
     * issue / delete - must not trigger the unsaved-changes prompt */
    _leave(url) {
      this._leaving = true;
      window.location.href = url;
    },

    /* cancellation mode: all invoice DATA is fixed by the original */
    get locked() {
      return !!this.cancelsId;
    },

    // the buyer-reference prefill: the client's default, else "-" while
    // e-invoicing is on (see the prefill in init)
    get defaultBuyerReference() {
      if (this.client && this.client.buyer_reference) return this.client.buyer_reference;
      return this.user.einvoice && this.client ? "-" : "";
    },

    get client() {
      return this.clients.find((c) => c.id === parseInt(this.inv.client_id)) || null;
    },
    get template() {
      return this.templates.find((t) => t.id === this.inv.template_id) || null;
    },
    get vats() {
      return this.user.vats || [];
    },
    get treatmentDef() {
      return this.treatments.find((t) => t.id === this.treatment) || null;
    },
    syncVatRate() {
      if (this.withVat) {
        if (!this.inv.vat_perc && !this.inv.items.length) {
          this.inv.vat_perc = this.vats[0] || "";
        }
        // items too: under a with-VAT treatment a rate-less item can only
        // be a leftover (draft saved without rates, items entered under a
        // no-VAT treatment before switching) - and the rate select has no
        // empty option, so "" USED TO display as the first option while
        // the payload sent null (the "all items show a rate but issuing
        // says one is missing" trap)
        this.inv.items.forEach((item) => {
          if (!item.vat_perc) item.vat_perc = this.vats[0] || "";
        });
      } else {
        this.inv.vat_perc = "";
      }
    },

    get withVat() {
      return this.treatmentDef ? this.treatmentDef.with_vat : this.treatment === "standard";
    },
    /* treatments the issuer may use: small-business ones for issuers
     * without a VAT scheme, regular ones for the others */
    get availableTreatments() {
      const smallBusiness = !this.user.vats_id;
      return this.treatments.filter(
        (t) => t.issuer === "any" || (t.issuer === "small_business") === smallBusiness
      );
    },
    /* only offer templates that support the treatment AND the user's
     * document language (templates with fixed wording declare theirs) */
    get templatesForTreatment() {
      const language = (this.user.locale_invoices || "en").split(/[-_]/)[0];
      return this.templates.filter((t) => {
        const features = t.features || {};
        // legacy templates stay resolvable for existing invoices but are
        // not offered for new ones
        if (t.deprecated && t.id !== this.inv.template_id) return false;
        if (!(features.vat_treatments || []).includes(this.treatment)) return false;
        if (features.languages && !features.languages.includes(language)) return false;
        return true;
      });
    },
    get clientMissingVatId() {
      return !!(
        this.treatmentDef &&
        this.treatmentDef.requires_vat_ids &&
        this.client &&
        !this.client.vat_id
      );
    },
    get isCrossBorder() {
      return !!(
        this.client &&
        this.client.country_id &&
        this.user.country_id &&
        this.client.country_id !== this.user.country_id
      );
    },
    get paymentDays() {
      const days = this.user.default_payment_days;
      return days === null || days === undefined ? 14 : days;
    },
    get minIssueDate() {
      // whichever is later: the last issued invoice or the start of the
      // current business year (not the anchor year the business began in)
      const last = this.user.last_invoice && this.user.last_invoice.date_issued;
      const candidates = [isoDay(last), isoDay(this.user.date_current_businessyear_start)];
      return candidates.filter(Boolean).sort().pop() || "";
    },
    get maxIssueDate() {
      // the server rejects dates in the next business year; mirror that
      return isoDayBefore(isoDay(this.user.date_next_businessyear_start));
    },

    /* defaults: user overrides template, both per entity (0 org / 1 m / 2 f)
     * and per invoice locale; only fields still holding an auto-filled or
     * empty value are overwritten (ported from gen1). */
    get prefillLabels() {
      return {
        salutation: t("prose.salutation"), body: t("prose.body_short"),
        footer: t("prose.footer"), valediction: t("prose.valediction"),
        payment_terms: t("prose.payment_terms"), signature: t("prose.signature"),
      };
    },

    fillDefaults(fromPresetChange = false, only = null) {
      // cancellation mode needs no special casing: prose starts
      // deselected and the per-field checkboxes gate the prefill chain;
      // vatIncl's inputs (client, treatment, profile default) are locked
      // constants there, so the display block is idempotent.
      // `only` limits the recompute to the named prose fields: a trigger
      // that can change just ONE default (items.length -> body) must not
      // drag unrelated hand-edited fields into the conflict dialog, nor
      // reset a manually flipped vatIncl.
      const client = this.client;
      const entity = client ? client.entity : 0;
      const defaults = this.user.defaults || {};
      if (this.withVat && !only) {
        if (client && defaults.vat_incl !== undefined && defaults.vat_incl !== 0) {
          this.vatIncl = defaults.vat_incl === 2;
        } else if (client) {
          this.vatIncl = entity > 0; // private person: gross; company: net
        }
      }
      // prefill chain: selected text preset beats the l10n baseline;
      // gendered fields hold [organisation, Mr., Mrs.] variants
      const conflicts = {};
      const preset = this.textPresets.find((p) => p.id === this.presetId);
      const pick = (source, field) => {
        const v = source && source[field];
        if (Array.isArray(v)) return v[entity] || v[0] || null;
        return v || null;
      };
      for (const field of ["salutation", "body", "footer", "valediction", "payment_terms", "signature"]) {
        if (only && !only.includes(field)) continue;
        if (fromPresetChange && preset && preset.strings && preset.strings[field] === null) {
          // the preset deselects this field - only at the moment the
          // preset is chosen, so a manual re-check afterwards sticks
          // (the preset has no value then; the l10n baseline fills in)
          this.proseEnabled[field] = false;
          this.inv[field] = "";
          delete this.autoFilled[field];
          continue;
        }
        if (!this.proseEnabled[field]) continue;
        // the payment line has a no-due-date variant; the prefill follows
        // the checkbox, hand-edited text survives via autoFilled as usual
        const source = field === "payment_terms" && !this.dueEnabled
          ? "payment_terms_no_due" : field;
        // the l10n BASELINE additionally has a lump-sum body variant
        // carrying ::amount_desc:: - the one entry both prints in the
        // prose and names the e-invoice line (BT-153). Text presets keep
        // a single body for both modes (preset beats baseline as usual).
        const baseline = field === "body" && !this.inv.items.length
          ? "body_lump_sum" : source;
        const value = pick(preset && preset.strings, source) || pick(this.proseDefaults, baseline);
        if (!value) continue;
        const current = this.inv[field];
        const previous = this.lastDefault[field];
        this.lastDefault[field] = value;
        if (!current || current === this.autoFilled[field]) {
          this.inv[field] = value;
          this.autoFilled[field] = value;
        } else if (!this.loading && current !== value && previous !== value) {
          // manually edited AND the trigger produced a DIFFERENT default
          // than before: do not clobber silently, but do not stay silent
          // either - collect and let the user decide (modal). An
          // unchanged default (most triggers leave most fields' defaults
          // alone) is no reason to ask: the earlier comparison against
          // the edited text flagged every edited field on every trigger,
          // and re-asked after the user had chosen to keep their text
          conflicts[field] = value;
        }
      }
      if (Object.keys(conflicts).length) {
        this.pendingPrefill = conflicts;
        bootstrap.Modal.getOrCreateInstance(
          document.getElementById("modal_prefill")
        ).show();
      }
    },

    applyPendingPrefill() {
      for (const [field, value] of Object.entries(this.pendingPrefill || {})) {
        this.inv[field] = value;
        this.autoFilled[field] = value;
      }
      this.pendingPrefill = null;
      bootstrap.Modal.getOrCreateInstance(
        document.getElementById("modal_prefill")
      ).hide();
    },

    /* amounts: entered values are interpreted as net or gross depending on
     * vatIncl; net values are what gets submitted. */
    convertEnteredAmounts(toGross) {
      const convert = (value, rate) => {
        if (!value || !rate) return value;
        const n = parseFloat(String(value).replace(",", "."));
        if (isNaN(n)) return value;
        const factor = 1 + this.parseAmount(rate) / 100;
        return (toGross ? n * factor : n / factor).toFixed(2);
      };
      this.inv.items.forEach((item) => {
        item.amount = convert(item.amount, item.vat_perc);
      });
      if (!this.inv.items.length) {
        this.inv.amount = convert(this.inv.amount, this.inv.vat_perc);
      }
    },
    parseAmount(value) {
      const n = parseFloat(String(value).replace(",", "."));
      return isNaN(n) ? 0 : n;
    },
    netOf(entered, vatPerc) {
      const n = this.parseAmount(entered);
      if (this.vatIncl && this.withVat && vatPerc) {
        return n / (1 + this.parseAmount(vatPerc) / 100);
      }
      return n;
    },
    itemNet(item) {
      return this.netOf(item.amount, item.vat_perc);
    },
    qtyOf(item) {
      // an EMPTIED field counts as 1 so totals never collapse mid-edit.
      // Any TYPED value stands as typed - the old `|| 1` fallback
      // silently rewrote an explicit 0 into quantity 1 on the issued
      // document. 0 is a free line (shows the price, totals 0.00),
      // negative a deduction line.
      if (!this.quantitiesEnabled) return 1;
      if (String(item.quantity ?? "").trim() === "") return 1;
      return this.parseAmount(item.quantity);
    },
    lineNet(item) {
      return this.itemNet(item) * this.qtyOf(item);
    },
    _headersValue(h) {
      // canonical captions value; {} = untyped
      const out = {};
      // "amount" deliberately excluded: its caption is static since
      // 2026-07-16 and stored presets may still carry old values
      for (const key of ["quantity", "desc"]) {
        const v = (h && h[key] || "").trim();
        if (v) out[key] = v;
      }
      return out;
    },
    presetMatchesType(p) {
      // the type only binds while items exist: an emptied table makes the
      // invoice open to any type again (the next pick re-establishes it).
      // Untyped preset or untyped invoice matches anything; otherwise the
      // captions CONTENT must be identical (headers content IS the type)
      if (!this.inv.items.length) return true;
      // the unit-code is part of the type: item units come ONLY from
      // presets (the form has no unit field), so admitting a preset
      // with a different unit would silently mix units on one invoice.
      // Strict equality - unlike captions there is no untyped leniency,
      // because units live per item and would actually diverge.
      if ((p.unit || "") !== (this.inv.items[0].unit || "")) return false;
      const mine = this._headersValue(this.itemHeaders);
      const theirs = this._headersValue(p.headers);
      if (!Object.keys(theirs).length || !Object.keys(mine).length) return true;
      return JSON.stringify(mine) === JSON.stringify(theirs);
    },
    addItemFromPreset(event) {
      const id = parseInt(event.target.value);
      event.target.value = ""; // a picker, not a value holder
      const p = this.itemPresets.find((x) => x.id === id);
      if (!p || !this.presetMatchesType(p)) return;  // disabled = other type
      const row = p; // each preset IS one item
      const opensTable = !this.inv.items.length;
      // type-level default: the preset that OPENS the item table decides
      // the initial quantities mode; afterwards the checkbox is the user's
      if (opensTable && p.quantities) {
        this.quantitiesEnabled = true;
      }
      // VAT rate: row prefill if the treatment carries VAT (else none);
      // a rate the current scheme does not offer (jurisdiction changed
      // after the preset was saved) falls back to the scheme default
      const presetRate = row.vat_perc ? String(parseFloat(row.vat_perc)) : "";
      const rate = this.withVat
        ? (this.vats.includes(presetRate) ? presetRate : this.vats[0] || "")
        : "";
      // amount: convert the preset's meaning (net/gross, one flag for
      // all rows) into the form's entry mode, using the row's rate
      let amount = row.amount ? String(parseFloat(row.amount)) : "";
      if (amount && this.withVat && rate && p.gross !== this.vatIncl) {
        const factor = 1 + this.parseAmount(rate) / 100;
        amount = (p.gross ? parseFloat(amount) / factor
                          : parseFloat(amount) * factor).toFixed(2);
      }
      this.inv.items.push({
        _uid: ++this._itemUid,
        desc: row.desc || "",
        amount,
        quantity: this.quantitiesEnabled ? "1" : "",
        unit: row.unit || "",
        vat_perc: rate,
      });
      // captions: a typed preset that OPENS the table establishes the type
      // and replaces leftover captions from deleted items; on a non-empty
      // table it only proposes when the invoice has none yet (manually
      // typed captions and untyped presets are left alone)
      const theirs = this._headersValue(p.headers);
      if (Object.keys(theirs).length &&
          (opensTable || !Object.keys(this._headersValue(this.itemHeaders)).length)) {
        this.itemHeaders = Object.assign(
          { quantity: "", desc: "" }, theirs
        );
      }
    },
    toggleQuantities() {
      this.quantitiesEnabled = !this.quantitiesEnabled;
      if (this.quantitiesEnabled) {
        this.inv.items.forEach((item) => {
          if (!item.quantity) item.quantity = "1";
        });
      }
    },
    get totalNet() {
      if (this.inv.items.length) {
        return this.inv.items.reduce((sum, item) => sum + this.lineNet(item), 0);
      }
      return this.netOf(this.inv.amount, this.inv.vat_perc);
    },
    get totalVat() {
      if (!this.withVat) return 0;
      if (this.inv.items.length) {
        return this.inv.items.reduce(
          (sum, item) => sum + (item.vat_perc ? this.lineNet(item) * this.parseAmount(item.vat_perc) / 100 : 0),
          0
        );
      }
      return this.inv.vat_perc ? this.totalNet * this.parseAmount(this.inv.vat_perc) / 100 : 0;
    },
    get totalGross() {
      return this.totalNet + this.totalVat;
    },

    _itemUid: 0, // stable x-for keys, so reordered rows keep their DOM

    addItem() {
      this.inv.items.push({
        _uid: ++this._itemUid,
        desc: "", amount: "", quantity: this.quantitiesEnabled ? "1" : "",
        // inherit the invoice's unit (= the type's unit): the form has
        // no unit field, and a bare "" row would break the same-type
        // homogeneity the preset matching enforces
        unit: (this.inv.items[0] || {}).unit || "",
        vat_perc: this.withVat ? this.vats[0] || "" : "",
      });
    },
    removeItem(index) {
      this.inv.items.splice(index, 1);
    },
    moveItem(index, delta) {
      const target = index + delta;
      if (target < 0 || target >= this.inv.items.length) return;
      const items = this.inv.items;
      [items[index], items[target]] = [items[target], items[index]];
    },

    payload() {
      return {
        client_id: parseInt(this.inv.client_id),
        template_id: this.inv.template_id,
        vat_treatment: this.treatment,
        date_issued: this.inv.date_issued,
        with_due_date: this.dueEnabled,
        date_due: this.dueEnabled ? this.inv.date_due || null : null,
        date_service_start: this.inv.date_service_start,
        date_service_end: this.inv.date_service_end,
        salutation: this.inv.salutation,
        body: this.inv.body,
        footer: this.inv.footer,
        valediction: this.inv.valediction,
        payment_terms: this.inv.payment_terms ?? "",
        signature: this.inv.signature,
        // internal note; null when empty (no deselect semantics - the
        // note is either there or not)
        comment: this.inv.comment || null,
        // one-sum line name (e-invoice BT-153, ::amount_desc:: in prose;
        // unused with items); deselected checkbox = deliberately none
        amount_desc: (this.user.einvoice || this.amountDescEnabled)
          ? (this.inv.amount_desc || null) : null,
        // e-invoice references: sent regardless of the toggle (a hidden
        // field keeps its value); the server stores them only on
        // e-invoices. The client's default goes as null = inherit, so
        // drafts and periodic templates follow later default changes
        buyer_reference: (() => {
          const value = (this.inv.buyer_reference || "").trim();
          const fallback = ((this.client && this.client.buyer_reference) || "").trim();
          return value && value !== fallback ? value : null;
        })(),
        order_reference: (this.inv.order_reference || "").trim() || null,
        amount: this.totalNet.toFixed(2),
        vat_perc: !this.inv.items.length && this.withVat && this.inv.vat_perc !== "" ? this.inv.vat_perc : null,
        item_headers: (() => {
          const h = this._headersValue(this.itemHeaders);
          return Object.keys(h).length ? h : null;
        })(),
        items: this.inv.items.map((item, i) => ({
          desc: item.desc,
          amount: this.itemNet(item).toFixed(2),
          quantity: this.quantitiesEnabled ? String(this.qtyOf(item)) : null,
          unit: item.unit || null,
          vat_perc: this.withVat && item.vat_perc !== "" ? item.vat_perc : null,
        })),
      };
    },

    phHint() {
      return placeholdersHint(this.placeholders.invoice);
    },

    // prose using a placeholder this invoice has no value for: the due
    // date switched off, or ::amount_desc:: (one-sum line name) on an
    // itemised invoice or with the name deselected. Only fields that
    // print: enabled ones, and payment terms not on cancellations
    get placeholderGaps() {
      const labels = { salutation: "prose.salutation", body: "prose.body_short",
                       payment_terms: "prose.payment_terms", footer: "prose.footer",
                       valediction: "prose.valediction", signature: "prose.signature" };
      const texts = {};
      for (const [field, key] of Object.entries(labels)) {
        if (!this.proseEnabled[field]) continue;
        if (field === "payment_terms" && this.cancelsId) continue;
        texts[t(key)] = this.inv[field];
      }
      const empty = {};
      if (!this.dueEnabled) empty["::date_due::"] = "placeholder.empty_date_due";
      const lineName = (this.user.einvoice || this.amountDescEnabled) && this.inv.amount_desc;
      if (this.inv.items.length || !lineName) {
        empty["::amount_desc::"] = "placeholder.empty_amount_desc";
      }
      // e-invoice references exist only on e-invoices; the buyer
      // reference is mandatory there (refused at issue if empty)
      if (!this.user.einvoice) empty["::buyer_reference::"] = "placeholder.empty_buyer_reference";
      if (!this.user.einvoice || !(this.inv.order_reference || "").trim()) {
        empty["::order_reference::"] = "placeholder.empty_order_reference";
      }
      return placeholderGaps(texts, empty);
    },

    toggleProse(field) {
      this.proseEnabled[field] = !this.proseEnabled[field];
      if (!this.proseEnabled[field]) {
        this.inv[field] = "";
        delete this.autoFilled[field];
      } else {
        // re-enabling one field fills that field - it must not raise
        // conflicts for other hand-edited fields
        this.fillDefaults(false, [field]);
      }
    },
    toggleAmountDesc() {
      if (this.user.einvoice) return; // required for e-invoices, not optional
      this.amountDescEnabled = !this.amountDescEnabled;
      if (!this.amountDescEnabled) this.inv.amount_desc = "";
    },

    /* A native date input holding an impossible date ("31.09.2026")
     * reports value "" plus validity.badInput - x-model only ever sees
     * the empty string, so without this check the payload silently
     * drops (draft) or omits the field. Marks every such field inline
     * and returns false; call before any request built from the form. */
    _datesValid() {
      const errors = {};
      document.querySelectorAll('input[type="date"][x-model^="inv."]').forEach((el) => {
        if (el.validity && el.validity.badInput) {
          errors[el.getAttribute("x-model").slice(4)] = [t("error.invalid_date")];
        }
      });
      if (!Object.keys(errors).length) return true;
      this.errors = errors;
      this.error = t("error.validation");
      return false;
    },

    draftPayload() {
      const p = this.payload();
      if (!p.client_id) delete p.client_id;
      if (!p.template_id) delete p.template_id;
      // drafts carry no issue date: it is decided at issue time (sent
      // with the issue request) - a stored one silently backdated
      delete p.date_issued;
      if (!p.date_service_start) delete p.date_service_start;
      if (!p.date_service_end) delete p.date_service_end;
      if (!this.inv.items.length && !this.inv.amount) delete p.amount;
      delete p.with_due_date;
      return p;
    },

    async deleteDraft() {
      if (!confirm(t("confirm.delete_draft_edits"))) return;
      this.busy = true;
      this.error = null;
      try {
        await api("/api/invoices/" + this.draftId, { method: "DELETE" });
        this._leave("/invoices");
      } catch (err) {
        // e.g. 409: a periodic claimed the draft meanwhile
        this.error = parseError(err).message;
        this.busy = false;
      }
    },

    async saveDraft(asNew = false) {
      if (!this._datesValid()) return;
      // the template draft IS the periodic's content: edits apply to
      // every invoice it issues from now on (already-issued ones are
      // frozen) - say so before persisting. Saving as a NEW draft
      // leaves the template untouched.
      if (this.periodicName && !asNew && !confirm(
        t("confirm.save_periodic_template", {name: this.periodicName})
      )) return;
      this.busy = true;
      this.error = null;
      this.errors = {};
      try {
        if (this.draftId && !asNew) {
          await api("/api/invoices/" + this.draftId, { method: "PUT", body: this.draftPayload() });
        } else {
          await api("/api/invoices/drafts", { method: "POST", body: this.draftPayload() });
        }
        this._leave("/invoices");
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = parsed.message;
      } finally {
        this.busy = false;
      }
    },

    async _submit(path, after) {
      this.busy = true;
      this.error = null;
      this.errors = {};
      try {
        const res = await api(path, { method: "POST", body: this.payload() });
        await after(res);
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = parsed.message;
      } finally {
        this.busy = false;
      }
    },

    preview() {
      if (!this._datesValid()) return;
      return this._submit("/api/invoices/preview", async (res) => {
        showDocument(t("common.preview"), res.final, res.output_mime);
      });
    },

    vatCheckBadge(c) {
      return vatCheckBadgeFor(c && { status: c.vat_check_status, at: c.vat_check_at });
    },
    vatCheckTooltip(c) {
      return vatCheckTooltipFor(c && { result: c.vat_check_result });
    },

    async verifyClientVat() {
      if (!this.client) return;
      // only the BZSt route authenticates with the user's own USt-IdNr.
      if (vatCheckRoute(this.client.vat_id) === "evatr" && !(this.user && this.user.vat_id)) {
        this.error = t("vatcheck.own_id_missing");
        return;
      }
      this.busy = true;
      this.error = null;
      try {
        const response = await vatVerifyQuery(this.user.vat_id, this.client);
        const res = await api("/api/clients/" + this.client.id + "/vat-check", {
          method: "POST", body: response,
        });
        const idx = this.clients.findIndex((c) => c.id === res.id);
        if (idx >= 0) this.clients.splice(idx, 1, res);
      } catch (err) {
        if (err.evatr) {
          this.error = err.message;
        } else {
          // the refusals are FIELD errors (vat_id: client has none, a
          // German id, own id missing) - this form has no vat_id field to
          // mark, so the generic "correct the fields below" banner pointed
          // at nothing. Show the messages themselves.
          const parsed = parseError(err);
          const messages = Object.values(parsed.fields).flat()
            .filter((m) => typeof m === "string");
          this.error = messages.length ? messages.join(" ") : parsed.message;
        }
      } finally {
        this.busy = false;
      }
    },

    // the issue button and its split-arrow alternative: keepDraft issues
    // the form's content as a NEW invoice and leaves the open draft as
    // stored (also possible for a periodic's template, after a warning)
    issue(keepDraft) {
      this.keepDraft = !!(keepDraft && this.draftId);
      return this.save();
    },

    save() {
      if (!this._datesValid()) return;
      if (this.editId) {
        // the deletion warning's sibling: replacing an issued document
        if (!confirm(t("confirm.reissue"))) return;
        return this._do_reissue();
      }
      // cross-border invoices get the advisory dialog (factors IMS does
      // not model; the user confirms they verified the treatment) instead
      // of the plain confirm - the pipeline's hard rules apply either way
      if (this.cancelsId) {
        // treatment is fixed by the original - the cross-border advisory
        // has nothing to decide here
        if (!confirm(t("confirm.issue_cancellation"))) return;
        return this.issueConfirmed();
      }
      // an extra invoice from a periodic's template may overlap its
      // billing cycle - this warning replaces the plain confirm
      const periodicExtra = this.keepDraft && this.periodicName;
      if (periodicExtra && !confirm(t("confirm.issue_keep_periodic", {name: this.periodicName}))) return;
      if (this.isCrossBorder) {
        bootstrap.Modal.getOrCreateInstance(
          document.getElementById("modal_crossborder")
        ).show();
        return;
      }
      if (!periodicExtra && !confirm(t("confirm.issue_invoice"))) return;
      return this.issueConfirmed();
    },

    async _do_reissue() {
      this.busy = true;
      this.error = null;
      this.errors = {};
      try {
        const res = await api("/api/invoices/" + this.editId, {
          method: "PUT", body: this.payload(),
        });
        this._leave("/invoices/" + res.id);
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = parsed.message;
      } finally {
        this.busy = false;
      }
    },

    issueConfirmed() {
      if (this.cancelsId) {
        return (async () => {
          this.busy = true;
          this.error = null;
          this.errors = {};
          try {
            const prose = {};
            for (const f of ["salutation", "body", "footer", "valediction", "signature"]) {
              prose[f] = this.proseEnabled[f] ? this.inv[f] || null : null;
            }
            // literal values: the server keeps the original's for empty ones
            prose.buyer_reference = (this.inv.buyer_reference || "").trim() || null;
            prose.order_reference = (this.inv.order_reference || "").trim() || null;
            const res = await api("/api/invoices/" + this.cancelsId + "/cancel", {
              method: "POST", body: prose,
            });
            this._leave("/invoices/" + res.id);
          } catch (err) {
            const parsed = parseError(err);
            this.errors = parsed.fields;
            this.error = parsed.message;
          } finally {
            this.busy = false;
          }
        })();
      }
      if (this.draftId && !this.keepDraft) {
        return (async () => {
          this.busy = true;
          this.error = null;
          this.errors = {};
          try {
            // persist current edits, then convert through the pipeline
            await api("/api/invoices/" + this.draftId, { method: "PUT", body: this.draftPayload() });
            const res = await api("/api/invoices/" + this.draftId + "/issue", {
              method: "POST",
              body: { with_due_date: this.dueEnabled, date_issued: this.inv.date_issued },
            });
            this._leave("/invoices/" + res.id);
          } catch (err) {
            const parsed = parseError(err);
            this.errors = parsed.fields;
            this.error = parsed.message;
          } finally {
            this.busy = false;
          }
        })();
      }
      // direct issue - also "issue, keep draft": the form's content
      // becomes a new invoice, the draft row stays as stored
      return this._submit("/api/invoices", async (res) => {
        this._leave("/invoices/" + res.id);
      });
    },

    onClientCreated(client) {
      this.clients.push(client);
      this.inv.client_id = client.id;
      this.showNewClient = false;
    },
  }));

  /* ------------------------------------------------------------ clients */
  Alpine.data("clientsPage", () => ({
    clients: [],
    error: null,
    loaded: false,

    async init() {
      try {
        this.clients = await api("/api/clients");
        this.loaded = true;
      } catch (err) {
        this.error = parseError(err).message;
      }
    },
  }));

  /* ------------------------------------------------------ client detail */
  /* -------------------------------------------------------- client form
   * Used by the client page and embedded in the invoice form ("new client"
   * without losing the invoice draft). `done` runs after a successful save.
   * There is no client DETAIL page (dropped like the other entities'):
   * the list jumps straight here, so delete lives here too. */
  Alpine.data("clientForm", (clientId, doneUrl) => ({
    clientId, // exposed for the template (delete only for existing)
    user: IMSUser(),
    countries: [],
    vatCheck: { status: null, at: null, result: null },
    client: {
      entity: 0,
      name: "",
      name_first: "",
      street: "",
      house_nr: "",
      zip_code: "",
      city: "",
      country_id: "",
      phone: "",
      email: "",
      vat_id: "",
      buyer_reference: "",
      comment: "",
      email_subject: "",
      email_body: "",
    },
    errors: {},
    error: null,
    busy: false,

    async init() {
      try {
        const refdata = await api("/api/refdata");
        this.countries = refdata.countries;
        this.client.country_id = this.user.country_id || "";
        if (clientId) {
          const existing = await api("/api/clients/" + clientId);
          for (const key of Object.keys(this.client)) {
            if (existing[key] !== null && existing[key] !== undefined) {
              this.client[key] = existing[key];
            }
          }
          this.vatCheck = { status: existing.vat_check_status,
                            at: existing.vat_check_at,
                            result: existing.vat_check_result };
        }
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    async save() {
      this.busy = true;
      this.error = null;
      this.errors = {};
      const body = Object.assign({}, this.client);
      if (body.entity === 0 || body.entity === "0") body.name_first = null;
      if (!body.vat_id) body.vat_id = null;
      // an untouched field is ABSENT data, not an empty string - the
      // validator rightly rejects "" as an email address
      if (!body.email) body.email = null;
      if (!body.buyer_reference) body.buyer_reference = null;
      // empty override -> null (fall back to the built-in localized default)
      if (!body.email_subject) body.email_subject = null;
      if (!body.email_body) body.email_body = null;
      try {
        const res = clientId
          ? await api("/api/clients/" + clientId, { method: "PUT", body })
          : await api("/api/clients", { method: "POST", body });
        if (doneUrl) {
          window.location.href = doneUrl.replace("__id__", res.id);
        } else {
          this.$dispatch("client-created", res);
        }
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = parsed.message;
      } finally {
        this.busy = false;
      }
    },

    vatCheckBadge() { return vatCheckBadgeFor(this.vatCheck); },
    vatCheckTooltip() { return vatCheckTooltipFor(this.vatCheck); },

    async verifyVat() {
      // only the BZSt route authenticates with the user's own USt-IdNr.
      if (vatCheckRoute(this.client.vat_id) === "evatr" && !(this.user && this.user.vat_id)) {
        this.error = t("vatcheck.own_id_missing");
        return;
      }
      // save first: the confirmation attests what is STORED (a save of
      // changed attested fields also resets any stale verification)
      this.busy = true;
      this.error = null;
      this.errors = {};
      const body = Object.assign({}, this.client);
      if (body.entity === 0 || body.entity === "0") body.name_first = null;
      if (!body.vat_id) body.vat_id = null;
      if (!body.email) body.email = null;
      if (!body.buyer_reference) body.buyer_reference = null;
      // empty override -> null (fall back to the built-in localized default)
      if (!body.email_subject) body.email_subject = null;
      if (!body.email_body) body.email_body = null;
      try {
        const saved = await api("/api/clients/" + this.clientId,
                                { method: "PUT", body });
        const response = await vatVerifyQuery(this.user.vat_id, saved);
        const res = await api("/api/clients/" + this.clientId + "/vat-check", {
          method: "POST", body: response,
        });
        this.vatCheck = { status: res.vat_check_status,
                          at: res.vat_check_at,
                          result: res.vat_check_result };
      } catch (err) {
        if (err.evatr) {
          this.error = err.message;
        } else {
          const parsed = parseError(err);
          this.errors = parsed.fields;
          this.error = parsed.message;
        }
      } finally {
        this.busy = false;
      }
    },

    async remove() {
      if (!confirm(t("confirm.delete_client"))) return;
      this.busy = true;
      try {
        await api("/api/clients/" + this.clientId, { method: "DELETE" });
        window.location.href = "/clients";
      } catch (err) {
        // e.g. 409: clients with invoices are protected
        this.error = parseError(err).message;
        this.busy = false;
      }
    },
  }));

  /* ----------------------------------------------------------- settings */
  /* ---------------------------------------------------------- periodics */
  Alpine.data("periodicsPage", () => ({
    periodics: [],
    drafts: [],
    editing: null,
    loaded: false,
    errors: {},
    error: null,
    busy: false,
    money,
    fmtDate,

    async init() {
      await this.load();
    },

    async load() {
      try {
        const [periodics, listing] = await Promise.all([
          api("/api/periodics"), api("/api/invoices/drafts"),
        ]);
        this.periodics = periodics;
        this.drafts = listing;
        this.loaded = true;
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    draftSlug(d) {
      const parts = [fmtDate(d.date_created)];
      if (d.client) parts.push(d.client.name_full);
      if (d.amount) parts.push(money(d.amount));
      return parts.join(" \u00b7 ");
    },

    /* drafts not claimed by ANOTHER periodic (own template stays offered);
     * items-carrying drafts are rejected server-side, filter them here too */
    get selectableDrafts() {
      const takenBy = {};
      for (const p of this.periodics) takenBy[p.template.id] = p.id;
      return this.drafts.filter((d) =>
        (!d.items || !d.items.length)
        && (takenBy[d.id] === undefined || takenBy[d.id] === (this.editing && this.editing.id))
      );
    },

    get frozen() {
      return !!(this.editing && this.editing.times_issued);
    },

    startNew() {
      this.errors = {};
      this.editing = {
        id: null, name: "", template_id: "", interval: 1,
        date_first: new Date().toISOString().slice(0, 10),
        pre_post: "false", times_issued: 0, comment: "",
      };
    },

    edit(p) {
      this.errors = {};
      this.editing = {
        id: p.id, name: p.name, template_id: p.template.id,
        interval: p.interval, date_first: isoDay(p.date_first),
        pre_post: String(p.pre_post), times_issued: p.times_issued,
        comment: p.comment || "",
      };
    },

    cancelEdit() {
      this.editing = null;
      this.errors = {};
    },

    async save() {
      this.busy = true;
      this.errors = {};
      this.error = null;
      const body = {
        name: this.editing.name,
        template_id: this.editing.template_id,
        interval: this.editing.interval,
        date_first: this.editing.date_first,
        pre_post: this.editing.pre_post === "true",
        comment: (this.editing.comment || "").trim() || null,
      };
      try {
        if (this.editing.id) {
          await api("/api/periodics/" + this.editing.id, { method: "PUT", body });
        } else {
          await api("/api/periodics", { method: "POST", body });
        }
        this.editing = null;
        await this.load();
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = parsed.message;
      } finally {
        this.busy = false;
      }
    },

    async remove() {
      if (!confirm(t("confirm.delete_periodic"))) return;
      this.busy = true;
      try {
        await api("/api/periodics/" + this.editing.id, { method: "DELETE" });
        this.editing = null;
        await this.load();
      } catch (err) {
        this.error = parseError(err).message;
      } finally {
        this.busy = false;
      }
    },
  }));

  /* ------------------------------------------------------- text presets */
  Alpine.data("textPresetsPage", () => ({
    presets: [],
    proseByLanguage: {},
    placeholders: {},
    enabled: {},
    editing: null, // working copy; null = list view
    loaded: false,
    errors: {},
    error: null,
    busy: false,

    async init() {
      await this.load();
    },

    async load() {
      try {
        const [presets, refdata] = await Promise.all([
          api("/api/text-presets"), api("/api/refdata"),
        ]);
        this.presets = presets;
        this.proseByLanguage = refdata.prose_defaults_by_language || {};
        this.placeholders = refdata.placeholders || {};
        this.loaded = true;
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    phHint(kind) {
      return placeholdersHint(this.placeholders[kind], true);
    },

    /* the l10n baseline for the language being edited - shown as
     * placeholder guidance (an empty field falls back to exactly this) */
    baseline(field, entity) {
      const language = (this.editing.language || "en").replace("-", "_").split("_")[0];
      const catalog = this.proseByLanguage[language] || this.proseByLanguage.en || {};
      // a reminder preset prefills LETTERS: its body falls back to the
      // reminder wording, not the invoice body; its subject to the
      // default reminder name
      if (this.editing.reminder && field === "body") field = "reminder_body";
      if (this.editing.reminder && field === "subject") field = "reminder_name";
      const value = catalog[field];
      if (Array.isArray(value)) return value[entity] || value[0] || "";
      return value || "";
    },

    _blankEnabled() {
      return {salutation: true, body: true, valediction: true,
              footer: true, payment_terms: true, payment_terms_no_due: true,
              signature: true};
    },

    toggleField(field) {
      this.enabled[field] = !this.enabled[field];
    },

    _blankStrings() {
      // gendered fields are variant lists; the UI writes only [0] for
      // body/valediction right now, further variants survive round-trips.
      // subject (reminder presets: the letter's printed subject) has no
      // deselect checkbox, so it never appears in `enabled`
      return {
        subject: "",
        salutation: ["", "", ""],
        body: [""],
        valediction: [""],
        footer: "",
        payment_terms: "",
        payment_terms_no_due: "",
        signature: "",
      };
    },

    startNew() {
      this.errors = {};
      this.enabled = this._blankEnabled();
      this.editing = { id: null, name: "", language: "", reminder: false,
                       comment: "", strings: this._blankStrings() };
    },

    edit(p) {
      this.errors = {};
      const strings = Object.assign(this._blankStrings(), JSON.parse(JSON.stringify(p.strings || {})));
      for (const [field, value] of Object.entries(strings)) {
        if (value === null) strings[field] = this._blankStrings()[field];
      }
      while (strings.salutation.length < 3) strings.salutation.push("");
      for (const field of ["body", "valediction"]) {
        if (!Array.isArray(strings[field])) strings[field] = [strings[field] || ""];
        if (!strings[field].length) strings[field] = [""];
      }
      this.enabled = this._blankEnabled();
      for (const [field, value] of Object.entries(p.strings || {})) {
        if (value === null) this.enabled[field] = false;
      }
      this.editing = { id: p.id, name: p.name, language: p.language,
                       reminder: !!p.reminder, comment: p.comment || "", strings };
    },

    cancelEdit() {
      this.editing = null;
      this.errors = {};
    },

    async save(asNew = false) {
      this.busy = true;
      this.errors = {};
      this.error = null;
      // three states per field: deselected -> explicit null (the preset
      // DISABLES the field); content -> stored; empty -> absent (falls
      // through to the built-in defaults)
      const strings = {};
      for (const [field, value] of Object.entries(this.editing.strings)) {
        if (this.enabled && this.enabled[field] === false) {
          strings[field] = null;
        } else if (Array.isArray(value)) {
          const trimmed = value.slice();
          while (trimmed.length && !trimmed[trimmed.length - 1].trim()) trimmed.pop();
          if (trimmed.length) strings[field] = trimmed;
        } else if (value.trim()) {
          strings[field] = value;
        }
      }
      const body = { name: this.editing.name, language: this.editing.language,
                     reminder: this.editing.reminder, strings,
                     comment: (this.editing.comment || "").trim() || null };
      try {
        if (this.editing.id && !asNew) {
          await api("/api/text-presets/" + this.editing.id, { method: "PUT", body });
        } else {
          await api("/api/text-presets", { method: "POST", body });
        }
        this.editing = null;
        await this.load();
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = parsed.message;
      } finally {
        this.busy = false;
      }
    },

    async remove() {
      if (!confirm(t("confirm.delete_tpreset"))) return;
      this.busy = true;
      try {
        await api("/api/text-presets/" + this.editing.id, { method: "DELETE" });
        this.editing = null;
        await this.load();
      } catch (err) {
        this.error = parseError(err).message;
      } finally {
        this.busy = false;
      }
    },
  }));

  /* ------------------------------------------------------- item presets */
  Alpine.data("itemPresetsPage", () => ({
    user: IMSUser(),
    presets: [],
    units: [], // UN/ECE Rec 20 unit codes (refdata; e-invoice BT-130)
    editing: null, // working copy; null = list view
    loaded: false,
    errors: {},
    error: null,
    busy: false,
    money,

    // the user's VAT scheme rates - same source as the invoice form's
    // per-item dropdown, so a preset can never carry a rate the form
    // would refuse to offer
    get vats() {
      return (this.user && this.user.vats) || [];
    },

    async init() {
      await this.load();
    },

    async load() {
      try {
        [this.presets, this.units] = await Promise.all([
          api("/api/item-presets"),
          this.units.length ? this.units : api("/api/refdata").then((r) => r.units || []),
        ]);
        this.loaded = true;
      } catch (err) {
        this.error = parseError(err).message;
      }
    },

    _rowUid: 0,
    _blankRow() {
      return { _uid: ++this._rowUid, desc: "", amount: "", vat_perc: "" };
    },
    _rowEmpty(row) {
      return !row.desc.trim() && !String(row.amount).trim();
    },
    // a blank trailing row is always ready for input (UI-only: empty
    // rows never become presets)
    ensureTrailingBlank() {
      const rows = this.editing.rows;
      if (!rows.length || !this._rowEmpty(rows[rows.length - 1])) {
        rows.push(this._blankRow());
      }
    },

    // NEW = bulk authoring: every non-blank row becomes its OWN preset
    // (named by its description), sharing language/gross/captions/
    // quantities entered once - a catalogue in one go
    startNew() {
      this.errors = {};
      this.editing = {
        id: null, language: "",
        rows: [],
        gross: "false",
        unit: "", // shared by all bulk rows, like gross
        headers: { quantity: "", desc: "" },
        quantities: true,
      };
      this.ensureTrailingBlank();
    },

    // EDIT = one preset, on its own (as ever)
    edit(p) {
      this.errors = {};
      this.editing = {
        id: p.id, name: p.name, language: p.language,
        desc: p.desc || "",
        amount: p.amount ? String(parseFloat(p.amount)) : "",
        gross: p.gross ? "true" : "false",
        vat_perc: p.vat_perc ? String(parseFloat(p.vat_perc)) : "",
        unit: p.unit || "",
        headers: Object.assign(
          { quantity: "", desc: "" }, p.headers || {}
        ),
        quantities: !!p.quantities,
        comment: p.comment || "",
      };
    },

    _singularBody(e) {
      return {
        name: e.name,
        language: e.language,
        desc: e.desc.trim() || null,
        amount: String(e.amount).trim() ? String(e.amount).trim().replace(",", ".") : null,
        gross: e.gross === "true",
        vat_perc: e.vat_perc ? e.vat_perc : null,
        unit: e.unit || null,
        headers: e.headers,
        quantities: e.quantities,
        comment: (e.comment || "").trim() || null,
      };
    },

    async save(asNew = false) {
      this.busy = true;
      this.errors = {};
      this.error = null;
      const e = this.editing;
      try {
        if (e.id) {
          const body = this._singularBody(e);
          if (asNew) {
            await api("/api/item-presets", { method: "POST", body });
          } else {
            await api("/api/item-presets/" + e.id, { method: "PUT", body });
          }
          this.editing = null;
        } else {
          // bulk authoring: one preset per non-blank row, sequential so
          // a failure (usually a name collision) points at ITS row;
          // presets created before the failure stay
          const rows = e.rows.filter((r) => !this._rowEmpty(r));
          while (rows.length) {
            const r = rows[0];
            await api("/api/item-presets", { method: "POST", body: {
              name: r.desc.trim(),
              language: e.language,
              desc: r.desc.trim() || null,
              amount: String(r.amount).trim() ? String(r.amount).trim().replace(",", ".") : null,
              gross: e.gross === "true",
              vat_perc: r.vat_perc ? r.vat_perc : null,
              unit: e.unit || null,
              headers: e.headers,
              quantities: e.quantities,
            } }).catch((err) => {
              err._rowDesc = r.desc;
              throw err;
            });
            rows.shift();
            // drop the created row from the editor so a retry after an
            // error does not duplicate it
            e.rows.splice(e.rows.findIndex((x) => x._uid === r._uid), 1);
          }
          this.editing = null;
        }
        await this.load();
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = (err._rowDesc ? '"' + err._rowDesc + '": ' : "") +
          (parsed.fields.name ? parsed.fields.name.join(", ") : parsed.message);
        await this.load(); // already-created rows show up in the list
      } finally {
        this.busy = false;
      }
    },

    async remove() {
      if (!confirm(t("confirm.delete_ipreset"))) return;
      this.busy = true;
      try {
        await api("/api/item-presets/" + this.editing.id, { method: "DELETE" });
        this.editing = null;
        await this.load();
      } catch (err) {
        this.error = parseError(err).message;
      } finally {
        this.busy = false;
      }
    },
  }));

  Alpine.data("settingsPage", () => ({
    refdata: null,
    user: null,
    textPresets: [],
    form: {},
    // which EU identifier applies: "none" | "vat" | "ku"; only the
    // selected one is submitted, the backend enforces exclusivity
    euIdKind: "none",
    // SMTP UI state
    smtpConfigured: false,
    portTouched: false,
    smtpBusy: false,
    smtpResult: null,   // {ok, message}
    errors: {},
    error: null,
    saved: false,
    busy: false,

    async init() {
      try {
        [this.refdata, this.user, this.textPresets] = await Promise.all([
          api("/api/refdata"), api("/api/user"), api("/api/text-presets"),
        ]);
        // reminder presets prefill payment reminders, never invoices -
        // they are not offerable as the invoice default (the invoice
        // form ignores such a default anyway)
        this.textPresets = this.textPresets.filter((p) => !p.reminder);
      } catch (err) {
        this.error = parseError(err).message;
        return;
      }
      const u = this.user;
      this.form = {
        username: u.username || "",
        password: "",
        password_2: "",
        entity: u.entity === null || u.entity === undefined ? 0 : u.entity,
        name: u.name || "",
        name_first: u.name_first || "",
        street: u.street || "",
        house_nr: u.house_nr || "",
        zip_code: u.zip_code || "",
        city: u.city || "",
        country_id: u.country_id || "",
        email: u.email || "",
        www: u.www || "",
        phone: u.phone || "",
        mobile: u.mobile || "",
        tax_number: u.tax_number || "",
        vat_id: u.vat_id || "",
        ku_id: u.ku_id || "",
        bank_name: u.bank_name || "",
        iban: u.iban || "",
        bic: u.bic || "",
        default_payment_days: u.default_payment_days === null || u.default_payment_days === undefined ? 14 : u.default_payment_days,
        default_due_notice: u.default_due_notice !== false,
        einvoice: !!u.einvoice,
        taxation_basis: u.taxation_basis || "issued",
        invoice_nr_generator_id: u.invoice_nr_generator_id || "",
        currency: u.currency || "",
        vats_id: u.vats_id || "",
        no_vat: !u.vats_id && u.set_up,
        date_businessyear_start: isoDay(u.date_businessyear_start),
        locale_interface: u.locale_interface || "",
        locale_invoices: u.locale_invoices || "",
        // outbound e-mail (SMTP). The password stays blank on load - a
        // blank submission keeps the stored one (smtp_configured tells us
        // whether one exists); typing replaces it.
        smtp_host: u.smtp_host || "",
        smtp_port: u.smtp_port || "",
        smtp_encryption: u.smtp_encryption || "none",
        smtp_username: u.smtp_username || "",
        smtp_password: "",
        smtp_bcc_self: !!u.smtp_bcc_self,
        // config-only: prose defaults live in text presets / l10n now
        defaults: {
          vat_incl: (u.defaults || {}).vat_incl || 0,
          template_id: (u.defaults || {}).template_id || "",
          text_preset_id: (u.defaults || {}).text_preset_id || "",
        },
      };
      // a saved password exists -> the field's placeholder says so, and a
      // blank submission keeps it
      this.smtpConfigured = !!u.smtp_configured;
      // the port is "custom" once the user edits it; until then the
      // encryption picker suggests the conventional port
      this.portTouched = !!u.smtp_port;
      this.euIdKind = u.vat_id ? "vat" : u.ku_id ? "ku" : "none";
      // the KU-IdNr option only exists for small-business profiles
      this.$watch("form.no_vat", (noVat) => {
        if (!noVat && this.euIdKind === "ku") this.euIdKind = "none";
      });
    },

    get frozen() {
      return this.user && this.user.businessyear_active;
    },

    get anchorLocked() {
      // the business-year anchor is immutable once any invoice exists
      return !!(this.user && this.user.last_invoice);
    },

    get generator() {
      if (!this.refdata) return null;
      return this.refdata.number_generators.find((g) => g.id === this.form.invoice_nr_generator_id) || null;
    },

    get businessYearEnd() {
      // UTC methods throughout: mixing UTC parsing ("YYYY-MM-DD") with
      // local-time setFullYear/setDate shifts a day west of Greenwich
      if (!this.form.date_businessyear_start) return "";
      const d = new Date(this.form.date_businessyear_start + "T00:00:00Z");
      if (isNaN(d)) return "";
      d.setUTCFullYear(d.getUTCFullYear() + 1);
      d.setUTCDate(d.getUTCDate() - 1);
      return d.toLocaleDateString(uiLocale(), { timeZone: "UTC" });
    },

    guessFromCountry() {
      if (this.frozen) return;
      const country = this.refdata.countries.find((c) => c.id === this.form.country_id);
      if (!country) return;
      if (country.currency) this.form.currency = country.currency;
      if (this.refdata.vat_rates.some((v) => v.id === this.form.country_id)) {
        this.form.vats_id = this.form.country_id;
        this.form.no_vat = false;
      }
    },

    // encryption picker suggests the conventional port, but never
    // overrides a port the user has typed (STARTTLS is commonly 587 but
    // 25 is valid too - the send path keys off the mode, not the port)
    suggestPort() {
      if (this.portTouched) return;
      this.form.smtp_port =
        { starttls: 587, ssltls: 465, none: 25 }[this.form.smtp_encryption] || "";
    },

    async testSmtp(mode) {
      this.smtpBusy = true;
      this.smtpResult = null;
      try {
        await api("/api/user/smtp-test", {
          method: "POST",
          body: {
            host: this.form.smtp_host,
            port: this.form.smtp_port ? parseInt(this.form.smtp_port) : 0,
            encryption: this.form.smtp_encryption,
            username: this.form.smtp_username || null,
            password: this.form.smtp_password || null,  // blank -> stored
            mode,
          },
        });
        this.smtpResult = {
          ok: true,
          message: mode === "test_email"
            ? t("settings.smtp_test_email_sent") : t("settings.smtp_test_ok"),
        };
      } catch (err) {
        this.smtpResult = { ok: false, message: parseError(err).message };
      } finally {
        this.smtpBusy = false;
      }
    },

    async save() {
      this.busy = true;
      this.error = null;
      this.saved = false;
      this.errors = {};
      const body = Object.assign({}, this.form);
      body.defaults = Object.assign({}, body.defaults);
      // SMTP: empty host/port/encryption submit as null (email OFF); a
      // blank password keeps the stored one, so drop it from the payload
      body.smtp_host = body.smtp_host || null;
      body.smtp_port = body.smtp_port ? parseInt(body.smtp_port) : null;
      body.smtp_encryption = body.smtp_host ? body.smtp_encryption : null;
      body.smtp_username = body.smtp_username || null;
      if (!body.smtp_password) delete body.smtp_password;
      if (!body.defaults.text_preset_id) delete body.defaults.text_preset_id;
      body.vats_id = body.no_vat ? null : body.vats_id || null;
      delete body.no_vat;
      if (!body.password) {
        delete body.password;
        delete body.password_2;
      }
      if (!body.email) body.email = null;
      if (!body.www) body.www = null;
      if (!body.phone) body.phone = null;
      if (!body.mobile) body.mobile = null;
      if (!body.locale_interface) body.locale_interface = null;
      if (!body.tax_number) body.tax_number = null;
      // only the selected EU identifier is submitted (backend enforces
      // exclusivity; the resolution prefers it over the Steuernummer)
      body.vat_id = this.euIdKind === "vat" ? body.vat_id || null : null;
      body.ku_id = this.euIdKind === "ku" ? body.ku_id || null : null;
      if (!body.bank_name) body.bank_name = null;
      if (!body.iban) body.iban = null;
      if (!body.bic) body.bic = null;
      try {
        this.user = await api("/api/user", { method: "PUT", body });
        this.saved = true;
        this.form.password = "";
        this.form.password_2 = "";
        this.form.smtp_password = "";
        this.smtpConfigured = !!this.user.smtp_configured;
        window.scrollTo({ top: 0, behavior: "smooth" });
      } catch (err) {
        const parsed = parseError(err);
        this.errors = parsed.fields;
        this.error = parsed.message;
      } finally {
        this.busy = false;
      }
    },
  }));
});
