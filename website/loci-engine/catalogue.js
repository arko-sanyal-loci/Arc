/* Public source catalogue only. No account, model, media, analytics or storage APIs. */
(() => {
  "use strict";
  const names = {paper: "Paper", module: "Module", research: "Research", component: "Component", other: "Record"};
  const allowedHosts = new Set(["github.com", "www.github.com", "raw.githubusercontent.com", "tdcommons.org", "www.tdcommons.org"]);
  const form = document.getElementById("catalogue-search");
  const search = document.getElementById("search");
  const type = document.getElementById("type");
  const status = document.getElementById("load-status");
  const sections = [...document.querySelectorAll(".entry-section")];
  let records = [];
  let timer;

  function text(value, fallback = "", limit = 2000) {
    return typeof value === "string" ? value.slice(0, limit) : fallback;
  }

  function sourceURL(value) {
    if (typeof value !== "string" || !value || value.length > 2048 || /[\\\u0000-\u0020\u007f]/.test(value) || value.startsWith("//")) return null;
    try {
      const url = new URL(value, window.location.href);
      if (url.username || url.password) return null;
      if (url.origin === window.location.origin && !/^[a-z][a-z0-9+.-]*:/i.test(value)) return url;
      return url.protocol === "https:" && allowedHosts.has(url.hostname) && (!url.port || url.port === "443") ? url : null;
    } catch { return null; }
  }

  function dateLabel(value) {
    if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}(?:T.*)?$/.test(value)) return "";
    const date = new Date(value.length === 10 ? value + "T00:00:00Z" : value);
    if (!Number.isFinite(date.getTime())) return "";
    return new Intl.DateTimeFormat("en-GB", {day: "numeric", month: "long", year: "numeric", timeZone: "Asia/Dhaka"}).format(date);
  }

  function element(tag, className, content) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== undefined) node.textContent = content;
    return node;
  }

  function record(entry, index) {
    if (!entry || typeof entry !== "object" || Array.isArray(entry)) throw new Error("Invalid catalogue record");
    const id = text(entry.id, "", 128);
    if (!/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(id) || !text(entry.title).trim()) throw new Error("Invalid record identity");
    let kind = text(entry.kind).toLowerCase();
    kind = ({papers: "paper", modules: "module", components: "component"})[kind] || kind;
    if (!Object.hasOwn(names, kind)) kind = "other";
    const authors = Array.isArray(entry.authors) ? entry.authors.filter(a => typeof a === "string").slice(0, 16).map(a => a.slice(0, 160)).join(", ") : text(entry.authors, "", 640);
    const result = {id, kind, title: text(entry.title, "", 1024), summary: text(entry.summary), status: text(entry.status, "Source record", 160),
      url: sourceURL(entry.url), revision: text(entry.source_revision, "", 160), path: text(entry.source_path, "", 640), authors,
      published: dateLabel(entry.published_on), index};
    result.find = [result.title, result.summary, result.status, result.kind, result.path, result.authors].join(" ").toLocaleLowerCase();
    return result;
  }

  function card(item) {
    const article = element("article", "entry-card");
    article.id = "entry-" + item.id;
    const heading = element("div", "card-meta");
    heading.append(element("span", "kind-label", names[item.kind]), element("span", "status-label", item.status));
    article.append(heading, element("h4", "", item.title));
    if (item.summary) article.append(element("p", "entry-summary", item.summary));
    if (item.authors) article.append(element("p", "entry-authors", "By " + item.authors));
    if (item.published) article.append(element("p", "entry-date", item.published));
    if (item.revision || item.path) {
      const provenance = element("dl", "entry-provenance");
      for (const [label, value] of [["Revision", item.revision], ["Path", item.path]]) {
        if (!value) continue;
        const row = element("div");
        const shown = label === "Revision" && /^[a-f0-9]{40}$/i.test(value) ? value.slice(0, 12) : value;
        const detail = element("dd", "", shown);
        if (shown !== value) detail.title = value;
        row.append(element("dt", "", label), detail);
        provenance.append(row);
      }
      article.append(provenance);
    }
    if (item.url) {
      const link = element("a", "source-link");
      link.href = item.url.href;
      link.rel = "noopener noreferrer";
      link.append(element("span", "", item.kind === "paper" ? "Read the source" : "Inspect the source"));
      const arrow = element("span", "", "↗");
      arrow.setAttribute("aria-hidden", "true");
      link.append(arrow);
      article.append(link);
    } else article.append(element("p", "unavailable", "Source link unavailable"));
    return article;
  }

  function render() {
    const query = search.value.trim().toLocaleLowerCase();
    const chosen = type.value;
    const shown = records.filter(item => (!query || item.find.includes(query)) && (!chosen || item.kind === chosen));
    for (const section of sections) {
      const kind = section.dataset.kind;
      const entries = shown.filter(item => item.kind === kind);
      const grid = section.querySelector(".entry-grid");
      grid.replaceChildren(...entries.map(card));
      section.querySelector(".kind-count").textContent = String(entries.length);
      section.hidden = !entries.length && (Boolean(query || chosen) || kind === "other");
      if (!entries.length && !section.hidden) grid.append(element("p", "empty-section", "No entries indexed in this section yet."));
    }
    document.getElementById("no-results").hidden = shown.length !== 0;
    status.textContent = "Showing " + shown.length + " of " + records.length + " source records" + (query || chosen ? " for your filters." : ".");
  }

  async function load() {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch("catalogue.json", {credentials: "omit", mode: "same-origin", cache: "no-store", signal: controller.signal});
      if (!response.ok) throw new Error("Catalogue unavailable");
      const data = await response.json();
      if (!data || !Array.isArray(data.entries) || data.entries.length > 500) throw new Error("Invalid catalogue");
      records = data.entries.map(record);
      if (new Set(records.map(item => item.id)).size !== records.length) throw new Error("Duplicate records");
      const date = dateLabel(data.updated_on);
      if (date) document.getElementById("updated-label").textContent = "Index updated " + date;
      const note = text(data.coverage?.note || data.coverage?.summary || data.coverage?.scope, "", 1200);
      if (note) document.getElementById("coverage-note").textContent = note;
      for (const option of type.options) {
        const count = option.value ? records.filter(item => item.kind === option.value).length : records.length;
        option.textContent = (option.value ? {paper: "Papers", module: "Modules", research: "Research", component: "Components"}[option.value] : "All types") + " (" + count + ")";
      }
      form.hidden = false;
      form.addEventListener("submit", event => event.preventDefault());
      search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(render, 120); });
      type.addEventListener("change", render);
      form.addEventListener("reset", () => { clearTimeout(timer); setTimeout(render, 0); });
      render();
    } catch {
      status.textContent = "The catalogue could not be loaded. The memento and source links remain available; you can also open the catalogue data.";
      for (const section of sections) section.hidden = true;
    } finally {
      clearTimeout(timeout);
      document.getElementById("catalogue-sections").setAttribute("aria-busy", "false");
    }
  }

  load();
})();
