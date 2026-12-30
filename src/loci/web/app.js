/* loci web console — vanilla JS, no build step.
   Anonymous from localhost: the server trusts loopback as admin, no login.
   Remote / strict mode: 401 pops the login overlay. UI language: 中/EN. */
const $ = (s) => document.querySelector(s);
const TOKEN_KEY = "loci.token";
const LANG_KEY = "loci.lang";
let token = localStorage.getItem(TOKEN_KEY) || "";
let me = null;                       // {label, role}
let memSelection = null;             // {name, isNew}

/* ---------- i18n ---------- */
const I18N = {
  en: {
    deskGroup:"Home", libraryGroup:"Library", serviceGroup:"Service", overview:"Overview",
    resetLayout:"Reset layout", aiMode:"Ask AI", filterTitle:"Filter by title or file name", filterLog:"Filter by actor, action or detail",
    indexDetails:"Index details", searchTip:"Search a term, then select a result to read its source and copy a citation.",
    askTip:"The configured model receives the question and matching passages.", noAI:"No model enabled here. Use local search to find passages.",
    navStudio: "Workspace",
    title: "loci console",
    tagline: "Shared memory layer for your AI coding tools",
    navBoard: "Dashboard", navGraph: "Graph", navDash: "Search", navMem: "Memories", navStats: "Index",
    navSources: "Sources", navQueries: "Queries", navAudit: "Activity log",
    phSearch: "Search the knowledge base…", phAsk: "Ask a question…",
    btnSearch: "Search", btnAsk: "Ask",
    searching: "Searching…", thinking: "Thinking… (LLM synthesis takes a few seconds)",
    hHarnesses: "Harnesses",
    optAll: "all", optShared: "shared", optHarness: "harness",
    btnNew: "＋ New memory", pickNote: "select a memory",
    btnSave: "Save", btnDelete: "Delete",
    phEditor: "pick a note on the left, or create a new one",
    btnIngest: "Re-index (ingest)", btnSummarize: "Re-summarize harnesses",
    qIntro: "Every search and question this instance answered, newest first.",
    qP1: "<b>Why it exists:</b> when several agents share one instance, «Codex got nothing» is usually a query that hit an empty or different index. Write auditing cannot see that; this can.",
    qP2: "<b>What is stored:</b> time, who, kind, the query text, hit count, the top result's location, and how long it took. The returned text is never stored.",
    qP3: "<b>Retention:</b> newest 500 in memory. Set <code>[http] query_log</code> to also append them to a JSONL file.",
    qP4: "<b>Sessions view:</b> the same log, grouped by where the answer came from and split by who asked. A row opens its full record; Select exports the picked ones as JSONL for an eval set.",
    auditIntro: "Who changed the knowledge base?",
    auditP1: "Records supported changes made through this service, such as editing or deleting memories, uploading files and starting indexing.",
    auditP2: "Use this to investigate unexpected changes. Search and Q&A history is on Queries. This is not undo or a complete file history; external file edits and other entry points may not be recorded.",
    auditP3: "Recent events are held in memory and cleared on restart. Identity is the access-token label or local user, not necessarily the AI application name. Log persistence depends on the backend and service setup.",
    adminRequired: "This connection cannot view activity records. Open your local loci console to check the service's access settings.",
    auditPreview: "This is a read-only preview with sample data. It is not connected to your activity records, and no administrator account is needed here.",
    thTime: "time", thWho: "who", thRole: "role", thAction: "action", thDetail: "detail",
    thKind: "kind", thQuery: "query", thHits: "hits", thTop: "top result", thMs: "took",
    srcIntro: "Directories and files that feed this index.",
    srcP1: "<b>Directories</b> come from <code>[[sources]]</code> in config.toml and are re-scanned by <code>loci ingest</code> / <code>loci watch</code>.",
    srcP2: "<b>Uploads</b> are dropped into the instance's memories tree and indexed immediately — no rebuild, no key in the way. Use it for a spec, a PDF, meeting notes you want every agent to find.",
    dropMain: "Drop files here, or", dropPick: "choose files",
    dropHint: "", thSource: "directory", thChunks: "chunks",
    uploading: "uploading…", uploadOk: (n, c) => `${n} → ${c} chunks`,
    uploadFail: (n, e) => `${n}: ${e}`,
    srcTotal: (c, f) => `${f} files · ${c} chunks indexed`,
    noSources: "No [[sources]] directories — uploads still work.",
    btnRefresh: "Refresh", noQueries: "No queries yet — search or ask something first.",
    queryTotal: (n) => `${n} recent`, ms: "ms",
    qViewSessions: "Sessions", qViewTable: "Table", qSearchPh: "Search queries and results…",
    harnessUnavailable: (why) => `Harness file browsing is not available in this build: ${why}. The harness summary on the dashboard still works.`,
    qSelect: "Select", qDone: "Done", qExport: "Export JSONL", qAll: "all",
    qNoSource: "no result", qRoot: "root", qLive: "live", qSlow: "slow",
    qMore: (n) => `Show ${n} more`, qGroups: "BY RESULT LOCATION",
    qExportNone: "Pick at least one query first.",
    qRetry: "Run this query again", qCopy: "Copy query text",
    qEmptySearch: "No queries match that search.",
    qDetail: (o) => `${o.kind} · ${o.label}${o.role ? " (" + o.role + ")" : ""} · ${o.hits} hit(s) · ${Math.round(o.ms)} ms`,
    qSelected: (n) => `${n} selected`, qRepeat: (n) => `${n}× asked`,
    noEvents: "No events yet — create or edit a memory in the Memories tab, then come back and watch it appear here.",
    loginTitle: "loci console",
    loginHint: "This instance requires a token. Paste one from [[auth.tokens]] in config.toml.",
    phToken: "Bearer token", btnSignin: "Sign in",
    expired: "session expired — sign in again", rejected: "token rejected",
    noHarness: "No [[harness]] entries configured.",
    noFiles: "(empty)",
    pickFile: "Pick a memory file on the left.",
    files: "files", chunks: "chunks", updated: "updated",
    fresh: "fresh", stale: "stale", missing: "missing",
    badgeTip: "digest out of date — click to regenerate",
    navGraph: "Graph",
    graphIntro: "How your notes point at each other.",
    graphP1: "<b>Connections come from <code>[[wikilinks]]</code></b> in indexed notes. Dashed nodes are unresolved targets.",
    graphP2: "Drag to rearrange. Select a note to explore its connections and search its contents.",
    graphEmpty: "No links yet — write a note containing [[another note]] and re-index.",
    graphChunks: "chunks", graphOut: "links to", graphIn: "linked from",
    graphSearch: "Search this note",
    backlinks: "backlinks",
    rgToday: "today", rg7d: "7 days", rg30d: "30 days", rgAll: "all",
    cardTotal: "total queries", cardSearch: "searches", cardAsk: "questions",
    cardAvg: "avg hits", cardZero: "zero-hit", cardChunks: "indexed chunks",
    cardMem: "memory notes", cardSrc: "source dirs",
    boardTop: "Top queries", boardMiss: "Zero-hit queries",
    boardSrc: "Chunks per source", boardAct: "Recent activity",
    none: "No missed queries", fileCount: "Indexed files", chunkCount: "Indexed passages",
    boardEmpty: "No queries in this range yet.",
    boardRangeNote: (n) => `based on ${n} logged queries`,
    indexing: "indexing…", summarizing: "summarizing…",
    confirmDelete: (n) => `Move ${n} to .trash?`,
    evTitle: "Evidence", evClose: "close", evCopy: "Copy citation",
    evCopied: "Copied", evTags: "tags", evScore: "similarity",
    hitHint: "Click a result to see the passage it came from.",
    errorPrefix: "error: ",
  },
  zh: {
    deskGroup:"主页", libraryGroup:"知识库", serviceGroup:"服务管理", overview:"使用概览",
    resetLayout:"重置布局", aiMode:"AI 问答", filterTitle:"筛选标题或文件名", filterLog:"筛选操作者、动作或详情",
    indexDetails:"索引详情", searchTip:"输入关键词，选择匹配段落即可查看原文、复制引用。",
    askTip:"问题和匹配段落会发送给已配置的模型。", noAI:"当前服务没有启用模型，可用本地检索查找原文。",
    navStudio: "工作台",
    title: "loci 管理台",
    tagline: "AI 编码工具的共享记忆层",
    navBoard: "看板", navDash: "检索", navMem: "记忆", navStats: "索引",
    navSources: "来源", navQueries: "查询", navAudit: "操作记录",
    phSearch: "搜索知识库…", phAsk: "输入问题…",
    btnSearch: "搜索", btnAsk: "提问",
    searching: "检索中…", thinking: "思考中…（LLM 合成需要几秒）",
    hHarnesses: "已连接的代码助手",
    optAll: "全部", optShared: "共享记忆", optHarness: "工具记忆",
    btnNew: "＋ 新建记忆", pickNote: "选择左侧记忆",
    btnSave: "保存", btnDelete: "删除",
    phEditor: "在左侧选择一条记忆，或新建一条",
    btnIngest: "重建索引（ingest）", btnSummarize: "重新生成 harness 摘要",
    qIntro: "查询记录包含哪些信息？",
    qP1: "<b>为什么要有：</b>多个 agent 共用一个实例时，「Codex 搜不到」往往是因为它查的是空索引或另一个索引。写入审计看不到这件事，这里能看到。",
    qP2: "<b>记录什么：</b>时间、操作者、类型、查询原文、命中数、首条结果位置、耗时。不记录返回的正文。",
    qP3: "<b>保留多久：</b>内存中最近 500 条。设置 <code>[http] query_log</code> 可另外追加写入 JSONL 文件。",
    qP4: "<b>会话视图：</b>同一份日志，按回答来源位置分组、按提问者拆分。点开一行看完整记录；「选择」可把选中的查询导出为 JSONL，用作评测集。",
    auditIntro: "谁修改了知识库？",
    auditP1: "记录通过本服务进行的记忆编辑、删除、上传和索引等受支持的操作。",
    auditP2: "用于排查意外改动；搜索和问答历史请看「查询」。这里不能撤销操作，也不是完整的文件历史，外部编辑或其他入口的操作可能不会被记录。",
    auditP3: "近期记录保存在内存，重启后清空。「操作者」是访问令牌的标签或本机身份，不一定是 AI 应用名。日志是否保存到磁盘取决于后端和服务配置。",
    adminRequired: "当前连接无权查看操作记录。请在本机 loci 控制台检查服务的访问设置。",
    auditPreview: "这是使用示例数据的只读预览，未连接你的真实操作记录，无需在这里创建管理员账号。",
    thTime: "时间", thWho: "操作者", thRole: "角色", thAction: "动作", thDetail: "详情",
    thKind: "类型", thQuery: "查询", thHits: "命中", thTop: "首条结果", thMs: "耗时",
    srcIntro: "哪些目录和文件会被索引？",
    srcP1: "<b>目录</b> 来自 config.toml 的 <code>[[sources]]</code>，由 <code>loci ingest</code> / <code>loci watch</code> 重新扫描。",
    srcP2: "<b>上传</b> 的文件放进实例的记忆目录并立即建索引——不用重建、不用先配 key。适合丢一份规格、PDF、会议记录，让所有 agent 都能搜到。",
    dropMain: "把文件拖到这里，或者", dropPick: "选择文件",
    dropHint: "", thSource: "目录", thChunks: "块数",
    uploading: "上传中…", uploadOk: (n, c) => `${n} → ${c} 块`,
    uploadFail: (n, e) => `${n}: ${e}`,
    srcTotal: (c, f) => `${f} 个文件 · 已索引 ${c} 块`,
    noSources: "没有配置 [[sources]] 目录——上传照样可用。",
    btnRefresh: "刷新", noQueries: "还没有查询——先去搜一下或提个问题。",
    queryTotal: (n) => `最近 ${n} 条`, ms: "毫秒",
    qViewSessions: "会话", qViewTable: "表格", qSearchPh: "搜索查询与结果位置…",
    harnessUnavailable: (why) => `此版本不支持查看 harness 文件：${why}。看板上的 harness 摘要仍然可用。`,
    qSelect: "选择", qDone: "完成", qExport: "导出 JSONL", qAll: "全部",
    qNoSource: "无结果", qRoot: "根目录", qLive: "进行中", qSlow: "慢",
    qMore: (n) => `再显示 ${n} 条`, qGroups: "按结果位置",
    qExportNone: "请先选中至少一条查询。",
    qRetry: "重新执行这条查询", qCopy: "复制查询文本",
    qEmptySearch: "没有匹配的查询。",
    qDetail: (o) => `${o.kind} · ${o.label}${o.role ? "（" + o.role + "）" : ""} · ${o.hits} 条命中 · ${Math.round(o.ms)} 毫秒`,
    qSelected: (n) => `已选 ${n} 条`, qRepeat: (n) => `提问 ${n} 次`,
    noEvents: "暂无事件——去「记忆」页新建或编辑一条，然后回来看它出现在这里。",
    loginTitle: "loci 管理台",
    loginHint: "本实例要求鉴权。请粘贴 config.toml 中 [[auth.tokens]] 里的 token。",
    phToken: "Bearer token", btnSignin: "登录",
    expired: "会话过期——请重新登录", rejected: "token 被拒绝",
    noHarness: "尚未配置 [[harness]] 条目。",
    noFiles: "（空）",
    pickFile: "在左侧选择一个记忆文件。",
    files: "个文件", chunks: "块", updated: "更新于",
    fresh: "最新", stale: "待更新", missing: "未生成",
    badgeTip: "摘要已过期——点击重新生成",
    navGraph: "图谱",
    graphIntro: "如何查看和调整笔记关系？",
    graphP1: "<b>连线来自已索引笔记的 <code>[[wiki 链接]]</code></b>；虚线节点表示尚未解析的目标。",
    graphP2: "拖动节点调整位置，选择笔记查看关联并搜索内容。",
    graphEmpty: "还没有链接——写一条包含 [[另一条笔记]] 的笔记并重新索引。",
    graphChunks: "块", graphOut: "链接到", graphIn: "被链接",
    graphSearch: "搜索这条笔记",
    backlinks: "反链",
    rgToday: "今天", rg7d: "7 天", rg30d: "30 天", rgAll: "全部",
    cardTotal: "总查询", cardSearch: "搜索", cardAsk: "提问",
    cardAvg: "平均命中", cardZero: "零命中", cardChunks: "已索引块",
    cardMem: "记忆条数", cardSrc: "来源目录",
    boardTop: "高频查询", boardMiss: "零命中查询",
    boardSrc: "来源分布", boardAct: "近期活动",
    none: "暂无未命中的查询", fileCount: "已索引文件", chunkCount: "已索引段落",
    boardEmpty: "该区间还没有查询记录。",
    boardRangeNote: (n) => `基于最近 ${n} 条查询日志`,
    indexing: "索引中…", summarizing: "总结中…",
    confirmDelete: (n) => `把 ${n} 移入 .trash？`,
    evTitle: "证据", evClose: "关闭", evCopy: "复制引用",
    evCopied: "已复制", evTags: "标签", evScore: "相似度",
    hitHint: "点开任意一条结果，查看它来自哪一段原文。",
    errorPrefix: "错误：",
  },
};
let lang = localStorage.getItem(LANG_KEY)
  || ((navigator.language || "en").toLowerCase().startsWith("zh") ? "zh" : "en");

/* ---------- theme: light (iOS flat white) by default, manual toggle ---------- */
const THEME_KEY = "loci.theme";
let theme = localStorage.getItem(THEME_KEY) === "dark" ? "dark" : "light";
function applyTheme() {
  document.documentElement.dataset.theme = theme;
  $("#theme-btn").textContent = theme === "dark" ? "☀" : "◐";
}
$("#theme-btn").addEventListener("click", () => {
  theme = theme === "dark" ? "light" : "dark";
  localStorage.setItem(THEME_KEY, theme);
  applyTheme();
  if (graphCache && !$("#tab-graph").classList.contains("hidden")) drawGraph(graphCache);
});
const t = (k, ...a) => {
  const v = (I18N[lang] ?? I18N.en)[k] ?? I18N.en[k] ?? k;
  return typeof v === "function" ? v(...a) : v;
};
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) =>
    ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[ch]));
}
function applyI18n() {
  document.documentElement.lang = lang;
  document.title = t("title");
  applyTheme();
  // dictionary strings are static code (no user input), so rich text is safe
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    // nav buttons carry an inline SVG icon; translating must replace only the
    // label span, not wipe the icon out of the button
    const label = el.querySelector(".nav-label");
    if (label) { label.textContent = t(el.dataset.i18n); return; }
    el.innerHTML = t(el.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-ph]").forEach((el) => el.placeholder = t(el.dataset.i18nPh));
  $("#lang-btn").textContent = lang === "zh" ? "EN" : "中文";
}
$("#lang-btn").addEventListener("click", () => {
  lang = lang === "zh" ? "en" : "zh";
  localStorage.setItem(LANG_KEY, lang);
  applyI18n();
  refreshActiveTab();
});

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts.headers || {}),
    },
  });
  if (res.status === 401) { showLogin(t("expired")); throw new Error("401"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function showLogin(msg = "") {
  $("#login-err").textContent = msg;
  $("#login").classList.remove("hidden");
}
async function trySignIn() {
  token = $("#token").value.trim();
  try {
    await api("/health");
    localStorage.setItem(TOKEN_KEY, token);
    $("#login").classList.add("hidden");
    await boot();
  } catch (e) {
    showLogin(e.message === "401" ? t("rejected") : e.message);
  }
}

const isAdmin = () => !!me && me.role === "admin";
const isEditor = () => !!me && ["editor", "admin"].includes(me.role);

/* ---------- tabs ---------- */
function refreshActiveTab() {
  const on = document.querySelector("nav button.on");
  const tab = on ? on.dataset.tab : "board";
  const btn = document.querySelector(`nav button[data-tab="${tab}"]`);
  const pt = $("#page-title");
  if (pt && btn) {
    const lbl = btn.querySelector(".nav-label");
    pt.textContent = lbl ? lbl.textContent : btn.textContent;
  }
  workspace.translate();
  if (tab === "studio") workspace.open();
  if (tab === "dash") setQueryMode(queryMode);
  if (tab === "board") loadBoard();
  if (tab === "graph") loadGraph();
  if (tab === "mem") loadMemories();
  if (tab === "stats") loadStats();
  if (tab === "sources") loadSources();
  if (tab === "queries") loadQueries();
  if (tab === "audit") loadAudit();
}
document.querySelectorAll("nav button[data-tab]").forEach((b) =>
  b.addEventListener("click", () => {
    document.querySelectorAll("nav button[data-tab]").forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    document.querySelectorAll("main section").forEach((s) => s.classList.add("hidden"));
    $(`#tab-${b.dataset.tab}`).classList.remove("hidden");
    $("main").scrollTop = 0;
    refreshActiveTab();
  })
);

/* ---------- overview ---------- */
/* [[wikilink]] -> clickable; clicking searches for that note */
function linkifyWiki(text) {
  const span = document.createElement("span");
  const re = /\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) span.append(text.slice(last, m.index));
    const b = document.createElement("button");
    b.className = "wikilink";
    b.textContent = m[1].trim();
    b.title = t("graphSearch");
    b.addEventListener("click", () => {
      $("#q").value = m[1].trim();
      document.querySelector('nav button[data-tab="dash"]').click();
      $("#qbtn").click();
    });
    span.append(b);
    last = m.index + m[0].length;
  }
  if (last < text.length) span.append(text.slice(last));
  return span;
}

function iconHtml(h) {
  return /\.(png|svg|jpe?g|gif|webp)$/i.test(h.icon)
    ? `<img src="/icons/${encodeURIComponent(h.icon)}" alt="">`
    : `<span class="icon">${esc(h.icon)}</span>`;
}

async function loadHarnessCards() {
  const { harness } = await api("/harness");
  const cards = $("#cards");
  cards.innerHTML = harness.map((h) => {
    const stale = h.summary.status === "stale" && isAdmin();
    return `
    <div class="card" data-name="${esc(h.name)}">
      <div class="head">${iconHtml(h)}
        <span class="name">${esc(h.display || h.name)}</span>
        <span class="badge ${esc(h.summary.status)}${stale ? " actionable" : ""}"
              ${stale ? `data-h="${esc(h.name)}" title="${esc(t("badgeTip"))}"` : ""}>${esc(t(h.summary.status))}</span>
      </div>
      <div class="meta">${Number(h.files) || 0} ${t("files")} · ${Number(h.chunks) || 0} ${t("chunks")}<br>${t("updated")} ${esc(h.last_updated || "—")}</div>
    </div>`;
  }).join("")
    || `<p class="muted">${t("noHarness")}</p>`;
  cards.querySelectorAll(".card").forEach((c) =>
    c.addEventListener("click", () => openDrilldown(c.dataset.name)));
  // "stale" badge is a button: one click regenerates that harness's digest
  cards.querySelectorAll(".badge.actionable").forEach((b) =>
    b.addEventListener("click", async (ev) => {
      ev.stopPropagation();                  // don't open the drilldown too
      if (b.dataset.busy) return;
      b.dataset.busy = "1";
      b.textContent = "…";
      try {
        await api("/harness", { method: "POST",
          body: JSON.stringify({ action: "summarize", name: b.dataset.h }) });
      } catch (e) { alert(e.message); }
      await loadHarnessCards();
    }));
}

/* ---------- search results + evidence pane ----------
   The text rendering above stays for Ask. Search results come back as
   structured `hits` (the same chunks the text was built from), so a click can
   show the passage the snippet was cut out of — the citation claim, checkable
   without leaving the console. Older servers return only `result`, and then
   the text view is used exactly as before. */
let hitList = [];
let evidenceAt = -1;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;      // user data — never innerHTML
  return node;
}

function scoreLabel(h) {
  return typeof h.distance === "number"
    ? `${t("evScore")} ${(1 - h.distance).toFixed(3)}`
    : "";
}

function noteTitle(source) {
  return String(source).split(/[\\/]/).pop().replace(/\.md$/i, "") || String(source);
}

function renderHits(hits) {
  const ul = $("#hits");
  ul.replaceChildren();
  hitList = Array.isArray(hits) ? hits : [];
  if (!hitList.length) { ul.classList.add("hidden"); return; }
  hitList.forEach((h, i) => {
    const li = el("li", "hit");
    li.tabIndex = 0;
    li.setAttribute("role", "button");
    const head = el("div", "hit-head");
    // People read titles, not filesystem paths: lead with the note name and
    // demote the full path to a muted single line under it.
    const title = h.title || noteTitle(h.source);
    // title-aware chunking makes the section breadcrumb often repeat the
    // title itself ("标题 › 标题") — strip the echo, keep sub-headings
    let sec = h.section ? String(h.section).replace(/^#+\s*/gm, "") : "";
    if (sec && sec.startsWith(title))
      sec = sec.slice(title.length).replace(/^\s*›\s*/, "");
    const label = title + (sec ? " › " + sec : "");
    head.append(el("span", "hit-title", label));
    if (typeof h.distance === "number") {
      head.append(el("span", "hit-score", (1 - h.distance).toFixed(2)));
    }
    const body = el("div", "hit-text",
      String(h.text || "").replace(/\s+/g, " ").slice(0, 160));
    li.append(head, el("div", "hit-path", h.source), body);
    const open = () => showEvidence(i);
    li.addEventListener("click", open);
    li.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); }
    });
    ul.append(li);
  });
  ul.classList.remove("hidden");
}

function showEvidence(i) {
  const h = hitList[i];
  if (!h) return;
  evidenceAt = i;
  document.querySelectorAll("#hits .hit").forEach((n, k) =>
    n.classList.toggle("on", k === i));
  $("#ev-crumb").textContent = h.source + (h.section ? " › " + h.section : "");
  $("#ev-score").textContent = scoreLabel(h);
  // [[wikilinks]] become clickable; the hit's own backlink count comes from
  // the graph map (fetched once, then cached for the session)
  $("#ev-body").replaceChildren(linkifyWiki(h.text || ""));
  const tags = String(h.tags || "").split(",").map((x) => x.trim()).filter(Boolean);
  const tagBox = $("#ev-tags");
  tagBox.replaceChildren(...tags.map((tg) => el("span", "tag", tg)));
  tagBox.classList.toggle("hidden", !tags.length);
  graphBacklinks(h.source).then((n) => {
    if (n == null) return;
    const bl = $("#ev-backlinks");
    bl.textContent = `${n} ${t("backlinks")}`;
    bl.classList.toggle("hidden", false);
  });
  $("#evidence").classList.remove("hidden");
  $("#query-wrap").classList.add("pane-open");
  $("#evidence").scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function closeEvidence() {
  evidenceAt = -1;
  $("#evidence").classList.add("hidden");
  $("#query-wrap").classList.remove("pane-open");
  document.querySelectorAll("#hits .hit.on").forEach((n) =>
    n.classList.remove("on"));
}

$("#ev-close").addEventListener("click", closeEvidence);
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && evidenceAt >= 0) closeEvidence();
});
$("#ev-copy").addEventListener("click", async () => {
  const h = hitList[evidenceAt];
  if (!h) return;
  const cite = h.source + (h.section ? " > " + h.section : "");
  const btn = $("#ev-copy");
  try {
    await navigator.clipboard.writeText(cite);
    btn.textContent = t("evCopied");
  } catch { btn.textContent = cite; }
  setTimeout(() => { btn.textContent = t("evCopy"); }, 1200);
});

let queryMode = "search", modelAvailable = null;
function setQueryMode(mode) {
  queryMode = mode;
  const ask = mode === "ask";
  for (const b of document.querySelectorAll("#query-mode button")) {
    b.classList.toggle("on", b.dataset.mode === mode);
    b.setAttribute("aria-pressed", String(b.dataset.mode === mode));
  }
  for (const id of ["#q","#qbtn"]) $(id).classList.toggle("hidden", ask);
  for (const id of ["#ask","#askbtn"]) $(id).classList.toggle("hidden", !ask);
  $("#search-tip").textContent = t(ask ? modelAvailable === false ? "noAI" : "askTip" : "searchTip");
}
$("#query-mode").onclick = e => {
  if (!e.target.dataset.mode) return;
  setQueryMode(e.target.dataset.mode);
  $(queryMode === "ask" ? "#ask" : "#q").focus();
};
async function runQuery() {
  const q = queryMode === "search" ? $("#q").value.trim() : "";
  const ask = queryMode === "ask" ? $("#ask").value.trim() : "";
  if (ask && modelAvailable === false) return;
  if (!q && !ask) return;
  const out = $("#answer"), ul = $("#hits");
  const busy = ask ? $("#askbtn") : $("#qbtn");
  const busyLabel = busy.textContent;
  busy.disabled = true;
  busy.textContent = t("searching");
  try {
    out.textContent = t("thinking");
    out.classList.remove("hidden");
    if (ask) {                                  // Ask keeps the text answer
      closeEvidence();
      ul.classList.add("hidden");
      out.classList.remove("hidden");
      out.textContent = "…";
      out.textContent = (await api("/ask", { method: "POST",
        body: JSON.stringify({ question: ask }) })).result;
      return;
    }
    const data = await api("/search", { method: "POST",
      body: JSON.stringify({ query: q || ask }) });
    if (Array.isArray(data.hits) && data.hits.length) {
      out.classList.add("hidden");
      renderHits(data.hits);
      if (matchMedia("(min-width:901px)").matches) showEvidence(0); else closeEvidence();
      return;
    }
    // no hits (or an older server that sends only `result`): text view
    ul.classList.add("hidden");
    closeEvidence();
    out.classList.remove("hidden");
    out.textContent = data.result;
  } catch (e) {
    out.classList.remove("hidden");
    out.textContent = t("errorPrefix") + e.message;
  } finally {
    busy.disabled = false;
    busy.textContent = busyLabel;
  }
}


/* ---------- harness drilldown: left file tree + right preview ----------
   Icons are hand-drawn SF-Symbols-style SVGs (no emoji): a folder glyph and
   a "memory" glyph (document outline with three linked synapse nodes). The
   tree renders fully expanded; folders collapse on click. */
const ICO = {
  chevron: '<svg class="chev" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5l7 7-7 7"/></svg>',
  dir: '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><path d="M3 7.2c0-1 .8-1.8 1.8-1.8h3.6c.5 0 1 .2 1.3.6l1.2 1.4h7.3c1 0 1.8.8 1.8 1.8v8.6c0 1-.8 1.8-1.8 1.8H4.8c-1 0-1.8-.8-1.8-1.8V7.2z"/></svg>',
  memory: '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="M6 3.8h8.2L19 8.6v10.6c0 1-.8 1.8-1.8 1.8H6c-1 0-1.8-.8-1.8-1.8V5.6c0-1 .8-1.8 1.8-1.8z"/><path d="M14 3.8v5h5"/><circle cx="8.6" cy="13.2" r="1.15" fill="currentColor" stroke="none"/><circle cx="12.6" cy="16.4" r="1.15" fill="currentColor" stroke="none"/><circle cx="15.6" cy="11.6" r="1.15" fill="currentColor" stroke="none"/><path d="M9.7 13.9l1.8 1.7 2.2-3.4 1 .6" stroke-width="1.3"/></svg>',
};

let drill = null;                       // {name, display, files, tree}

async function openDrilldown(name) {
  try {
    const data = await api(`/harness-files?name=${encodeURIComponent(name)}`);
    drill = { ...data, tree: buildTree(data.files), name };
    $("#drilldown").classList.remove("hidden");
    $("#dd-title").textContent = data.display;
    renderTree();
    // land on the harness digest when one exists, else prompt
    const digest = `harness/${name}.md`;
    const hasDigest = await api("/memories").then(
      (r) => r.memories.some((m) => m.name === digest)).catch(() => false);
    if (hasDigest) {
      const { text } = await api(`/memory?name=${encodeURIComponent(digest)}`);
      $("#dd-view").textContent = text;
    } else {
      $("#dd-view").textContent = t("pickFile");
    }
    $("#drilldown").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (e) {
    // The native build has no harness-file browsing: its endpoint returns 404
    // on purpose. An alert() here blocks the Tauri window and conveys nothing;
    // show the reason where the user was already looking.
    $("#drilldown").classList.remove("hidden");
    $("#dd-title").textContent = name;
    $("#dd-tree").replaceChildren();
    $("#dd-view").textContent = t("harnessUnavailable", e.message);
  }
}

function buildTree(files) {
  const root = { dirs: new Map(), files: [] };
  for (const f of files) {
    const parts = f.rel.split("/");
    let node = root;
    parts.forEach((p, i) => {
      if (i === parts.length - 1) node.files.push({ name: p, ...f });
      else {
        if (!node.dirs.has(p)) node.dirs.set(p, { dirs: new Map(), files: [] });
        node = node.dirs.get(p);
      }
    });
  }
  return root;
}

function renderTree() {
  const tree = $("#dd-tree");
  tree.innerHTML = "";

  const fileLi = (f) => {
    const li = document.createElement("li");
    li.className = "file";
    li.innerHTML = ICO.memory;                  // static glyph; the name is data
    const name = document.createElement("span");
    name.className = "fname";
    name.textContent = f.name;
    li.append(name);
    li.addEventListener("click", () => {
      tree.querySelectorAll("li.file.on").forEach((x) => x.classList.remove("on"));
      li.classList.add("on");
      openDrillFile(f);
    });
    return li;
  };

  const dirUl = (node, depth) => {          // fully expanded by default
    const ul = document.createElement("ul");
    for (const [name, child] of [...node.dirs.entries()].sort((a, b) =>
      a[0].localeCompare(b[0]))) {
      const li = document.createElement("li");
      li.className = "dir";
      const head = document.createElement("div");
      head.className = "dir-head";
      head.innerHTML = ICO.chevron + ICO.dir;   // static glyphs; the name is data
      const label = document.createElement("span");
      label.textContent = name;
      head.append(label);
      head.addEventListener("click", () => li.classList.toggle("closed"));
      li.appendChild(head);
      li.appendChild(dirUl(child, depth + 1));
      ul.appendChild(li);
    }
    for (const f of node.files.sort((a, b) => a.name.localeCompare(b.name))) {
      ul.appendChild(fileLi(f));
    }
    return ul;
  };

  // top level: root files first, then folders
  tree.appendChild(dirUl(drill.tree, 0));
}

async function openDrillFile(f) {
  const view = $("#dd-view");
  view.textContent = "…";
  try {
    const { text } = await api(`/source-file?path=${encodeURIComponent(f.path)}`);
    view.textContent = `# ${f.rel}\n\n${text}`;
  } catch (e) { view.textContent = t("errorPrefix") + e.message; }
}

$("#drill-close").addEventListener("click", () => {
  drill = null;
  $("#drilldown").classList.add("hidden");
});

/* ---------- memories ---------- */
async function loadMemories() {
  const { memories } = await api("/memories");
  const filter = $("#mem-filter").value;
  const seen = new Set(memories.filter((m) => m.harness).map((m) => m.harness));
  const sel = $("#mem-filter");
  const opts = ["", "shared", ...seen];
  if ([...sel.options].map((o) => o.value).join(",") !== opts.join(",")) {
    sel.replaceChildren(...opts.map((v) => {
      const o = document.createElement("option");
      o.value = v;
      o.textContent = v === "" ? t("optAll") : v === "shared" ? t("optShared") : v;
      return o;
    }));
    sel.value = filter && opts.includes(filter) ? filter : "";
  }
  const list = $("#mem-list");
  // A title is file content — any agent with write access sets one through
  // brain_remember — so it goes in as text, never through innerHTML: a title
  // of `<img src=x onerror=…>` used to run script in this console the moment
  // the Memories tab opened (and loopback is admin here).
  list.replaceChildren(...memories
    .filter((m) => !filter || m.group === filter || m.harness === filter)
    .map((m) => {
      const li = document.createElement("li");
      li.dataset.name = m.name;
      li.tabIndex = 0;
      li.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openMemory(m.name); }
      });
      if (memSelection?.name === m.name) li.classList.add("on");
      li.append(document.createTextNode(m.title || m.name));
      const small = document.createElement("small");
      small.textContent = `${m.harness ? m.harness : t("optShared")} · ${m.mtime} · ${m.size}B`;
      li.append(small);
      li.addEventListener("click", () => openMemory(m.name));
      return li;
    }));
  $("#mem-new").style.display = isEditor() ? "" : "none";
}

async function openMemory(name) {
  const { text } = await api(`/memory?name=${encodeURIComponent(name)}`);
  memSelection = { name, isNew: false };
  $("#mem-title").textContent = name;
  $("#mem-text").value = text;
  $("#mem-save").classList.toggle("hidden", !isEditor());
  $("#mem-del").classList.toggle("hidden", !(isEditor() && !name.startsWith("harness/")));
  highlightMem(name);
}

function highlightMem(name) {
  document.querySelectorAll("#mem-list li").forEach((li) =>
    li.classList.toggle("on", li.dataset.name === name));
}

function newMemory() {
  memSelection = { isNew: true };
  $("#mem-title").textContent = t("btnNew");
  $("#mem-text").value = "";
  $("#mem-save").classList.remove("hidden");
  $("#mem-del").classList.add("hidden");
}

async function saveMemory() {
  const text = $("#mem-text").value;
  try {
    if (memSelection?.isNew) {
      const first = text.split("\n").find((l) => l.trim()) || "memory";
      const title = first.replace(/^#*\s*/, "").slice(0, 60);
      await api("/memory", { method: "POST",
        body: JSON.stringify({ title, text }) });
    } else {
      await api("/memory", { method: "POST",
        body: JSON.stringify({ name: memSelection.name, text }) });
    }
    memSelection = null;
    $("#mem-title").textContent = t("pickNote");
    await loadMemories();
  } catch (e) { alert(e.message); }
}

async function deleteMemory() {
  if (!memSelection?.name) return;
  if (!confirm(t("confirmDelete", memSelection.name))) return;
  await api(`/memory?name=${encodeURIComponent(memSelection.name)}`,
    { method: "DELETE" });
  memSelection = null;
  $("#mem-title").textContent = t("pickNote");
  $("#mem-text").value = "";
  $("#mem-save").classList.add("hidden");
  $("#mem-del").classList.add("hidden");
  await loadMemories();
}

/* ---------- index / audit ---------- */
async function loadStats() {
  const { stats, harness } = await api("/stats");
  let text = stats;
  if (harness?.length) {
    text += "\n" + t("hHarnesses") + ":\n" + harness.map((h) =>
      `  ${h.name}  ${h.files} ${t("files")} / ${h.chunks} ${t("chunks")}  ${t("updated")}: ${t(h.summary.status)}`).join("\n");
  }
  $("#stats-out").textContent = text;
  const summary = $("#index-summary");
  summary.replaceChildren();
  const data = await api("/sources").catch(() => null);
  if (data?.indexed) {
    for (const [key, value] of [["fileCount",data.indexed.files],["chunkCount",data.indexed.chunks],["cardSrc",data.sources?.length]]) {
      if (value == null) continue;
      const card = el("div","stat-card");
      card.append(el("div","k",t(key)),el("div","v",value));
      summary.append(card);
    }
  }
  $("#ingest-btn").style.display = isAdmin() ? "" : "none";
  $("#summarize-btn").style.display = isAdmin() ? "" : "none";
}

function filterRows(selector, input) {
  const needle = $(input).value.trim().toLowerCase();
  for (const row of document.querySelectorAll(selector)) {
    row.hidden = !(row.textContent + " " + (row.dataset.name || "")).toLowerCase().includes(needle);
  }
}
$("#audit-find").oninput = () => filterRows("#audit-table tbody tr","#audit-find");
$("#audit-refresh").onclick = loadAudit;
$("#mem-find").oninput = () => filterRows("#mem-list li","#mem-find");
new MutationObserver($("#mem-find").oninput).observe($("#mem-list"),{childList:true});
async function loadAudit() {
  const admin = isAdmin();
  $("#audit-find").parentElement.classList.toggle("hidden", !admin);
  $("#audit-hint").classList.toggle("hidden", admin);
  $("#audit-wrap").classList.toggle("hidden", !admin);
  if (!admin) { $("#audit-hint").textContent = t(me?.preview ? "auditPreview" : "adminRequired"); return; }
  const body = $("#audit-table tbody");
  body.replaceChildren();
  try {
    const { audit } = await api("/audit");
    for (const a of audit) {
      const row = document.createElement("tr");
      for (const value of [a.ts, a.label, a.label === "local" && a.role === "admin" ? (lang === "zh" ? "本机" : "Local") : a.role, a.action, a.detail]) {
        const cell = document.createElement("td");
        cell.textContent = value ?? "";
        row.append(cell);
      }
      body.append(row);
    }
    $("#audit-find").oninput();
    if (!audit.length) {
      $("#audit-hint").textContent = lang === "zh" ? "本次服务启动后还没有操作记录。搜索记录请查看「查询」。" : "No changes recorded since this service started. For searches, open Queries.";
      $("#audit-hint").classList.remove("hidden");
    }
  } catch (error) {
    $("#audit-hint").textContent = String(error.message);
    $("#audit-hint").classList.remove("hidden");
  }
}

async function runIngest() {
  $("#busy").textContent = t("indexing");
  try {
    const { result } = await api("/ingest", { method: "POST", body: "{}" });
    $("#busy").textContent = "";
    await loadStats();
    $("#stats-out").textContent += "\n\n" + result;
  } catch (e) { $("#busy").textContent = e.message; }
}

async function runSummarize() {
  $("#busy").textContent = t("summarizing");
  try {
    const { result } = await api("/harness",
      { method: "POST", body: JSON.stringify({ action: "summarize" }) });
    $("#busy").textContent = "";
    await loadStats();
    $("#stats-out").textContent += "\n\n" + result;
  } catch (e) { $("#busy").textContent = e.message; }
}

/* ---------- sources: directory list + upload ----------
   The upload posts one file as base64 to /upload; the server stores it in the
   instance's memories tree and indexes it before answering, so a dropped spec
   is searchable the moment the row says "done". */
async function loadSources() {
  const data = await api("/sources").catch(() => null);
  const tbody = $("#sources-table tbody");
  const rows = (data?.sources || []);
  if (!rows.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 2;
    td.className = "muted";
    td.textContent = t("noSources");
    tr.append(td);
    tbody.replaceChildren(tr);
  } else {
    tbody.replaceChildren(...rows.map((r) => {
      const tr = document.createElement("tr");
      const a = document.createElement("td");
      a.textContent = r.path;
      if (!r.chunks) a.className = "muted";
      const b = document.createElement("td");
      b.textContent = String(r.chunks);
      tr.append(a, b);
      return tr;
    }));
  }
  if (data?.indexed) {
    $("#src-summary").textContent =
      t("srcTotal", data.indexed.chunks, data.indexed.files);
  }
  if (data?.accepted) {
    $("#file-input").accept = data.accepted.join(",");
    $("#drop-hint").textContent =
      data.accepted.join(" ") + " · ≤ " + Math.round(data.max_bytes / (1 << 20)) + " MiB";
  }
}

function uploadRow(name) {
  const li = document.createElement("li");
  li.className = "upload-item";
  const label = document.createElement("span");
  label.textContent = `${name} — ${t("uploading")}`;
  li.append(label);
  $("#upload-list").append(li);
  return (text, ok) => {
    label.textContent = text;
    li.classList.toggle("ok", !!ok);
    li.classList.toggle("bad", !ok);
  };
}

function readAsBase64(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onerror = () => reject(new Error("read failed"));
    fr.onload = () => resolve(String(fr.result).split(",", 2)[1] || "");
    fr.readAsDataURL(file);
  });
}

async function uploadFiles(files) {
  for (const file of files) {
    const done = uploadRow(file.name);
    try {
      const data = await readAsBase64(file);
      const res = await api("/upload", {
        method: "POST",
        body: JSON.stringify({ name: file.name, data }),
      });
      done(t("uploadOk", res.file, res.chunks), true);
    } catch (e) {
      done(t("uploadFail", file.name, e.message), false);
    }
  }
  await loadSources();
}

$("#src-refresh").addEventListener("click", loadSources);
$("#file-input").addEventListener("change", (ev) => {
  const files = Array.from(ev.target.files || []);
  ev.target.value = "";                    // so the same file can be re-picked
  if (files.length) uploadFiles(files);
});
(() => {
  const zone = $("#drop-zone");
  if (!zone) return;
  ["dragenter", "dragover"].forEach((evt) =>
    zone.addEventListener(evt, (ev) => {
      ev.preventDefault();
      zone.classList.add("over");
    }));
  ["dragleave", "drop"].forEach((evt) =>
    zone.addEventListener(evt, (ev) => {
      ev.preventDefault();
      if (evt === "dragleave" && zone.contains(ev.relatedTarget)) return;
      zone.classList.remove("over");
    }));
  zone.addEventListener("drop", (ev) => {
    const files = Array.from(ev.dataTransfer?.files || []);
    if (files.length) uploadFiles(files);
  });
})();

/* ---------- dashboard (数据看板): aggregates over the query log ---------- */
let boardRange = "7d";

function withinRange(ts, range) {
  if (range === "all") return true;
  const day = ts.slice(0, 10);
  const today = new Date();
  const d = (n) => new Date(today - n * 86400000).toISOString().slice(0, 10);
  if (range === "today") return day === d(0);
  if (range === "7d") return day >= d(6);
  return day >= d(29);
}

async function loadBoard() {
  loadHarnessCards();                    // tools strip lives on the board
  let rows = [];
  let sources = [];
  let memories = 0;
  let indexed = { chunks: 0, files: 0 };
  try {
    const [q, s, m] = await Promise.all([
      api("/queries?limit=500"),
      api("/sources").catch(() => ({ sources: [], indexed: { chunks: 0, files: 0 } })),
      api("/memories").catch(() => ({ memories: [] })),
    ]);
    rows = q.queries || [];
    sources = s.sources || [];
    memories = (m.memories || []).length;
    indexed = s.indexed || indexed;
  } catch (e) { /* render with zeros below */ }

  const scoped = rows.filter((r) => withinRange(r.ts || "", boardRange));
  const searches = scoped.filter((r) => r.kind === "search").length;
  const asks = scoped.length - searches;
  const withHits = scoped.filter((r) => (r.hits || 0) > 0);
  const avgHits = scoped.length
    ? (scoped.reduce((a, r) => a + (r.hits || 0), 0) / scoped.length) : 0;
  const zeroPct = scoped.length ? Math.round((scoped.length - withHits.length) * 100 / scoped.length) : 0;

  const cards = [
    [t("cardTotal"), scoped.length, ""],
    [t("cardSearch"), searches, ""],
    [t("cardAsk"), asks, ""],
    [t("cardAvg"), avgHits.toFixed(1), ""],
    [t("cardZero"), zeroPct + "%", zeroPct >= 30 ? (lang === "zh" ? "未命中率偏高" : "High zero-hit rate") : ""],
    [t("cardChunks"), indexed.chunks, ""],
    [t("cardMem"), memories, ""],
    [t("cardSrc"), sources.length, ""],
  ];
  const grid = $("#board-cards");
  grid.replaceChildren(...cards.map(([k, v, note]) => {
    const card = document.createElement("div");
    card.className = "stat-card" + (note ? " warn" : "");
    const kk = document.createElement("div"); kk.className = "k"; kk.textContent = k;
    const vv = document.createElement("div"); vv.className = "v"; vv.textContent = String(v);
    card.append(kk, vv);
    if (note) { const ss = document.createElement("div"); ss.className = "s"; ss.textContent = note; card.append(ss); }
    return card;
  }));

  // top queries by frequency (case/whitespace-normalized)
  const freq = new Map();
  for (const r of scoped) {
    const key = (r.query || "").trim().toLowerCase();
    if (!key) continue;
    const e = freq.get(key) || { n: 0, hits: 0 };
    e.n += 1; e.hits += (r.hits || 0);
    freq.set(key, e);
  }
  const top = [...freq.entries()].sort((a, b) => b[1].n - a[1].n).slice(0, 8);
  const topOl = $("#board-topq");
  topOl.replaceChildren(...top.map(([text, e]) => {
    const li = document.createElement("li");
    li.append(document.createTextNode(text));
    li.append(Object.assign(document.createElement("span"),
      { className: "n", textContent: `×${e.n} · ${e.hits} hits` }));
    return li;
  }));
  if (!top.length) {
    const li = document.createElement("li");
    li.className = "muted"; li.textContent = t("boardEmpty");
    topOl.replaceChildren(li);
  }

  // zero-hit queries: the diagnostic this board exists for
  const miss = [...new Set(scoped.filter((r) => !(r.hits > 0))
    .map((r) => (r.query || "").trim()).filter(Boolean))].slice(0, 8);
  const missUl = $("#board-miss");
  missUl.replaceChildren(...miss.map((text) => {
    const li = document.createElement("li");
    li.className = "miss";
    li.textContent = text;
    return li;
  }));
  if (!miss.length) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent = "✓ " + t("none");
    missUl.replaceChildren(li);
  }

  // chunks per source, bars scaled to the largest
  const per = sources.map((s) => [s.path, s.chunks || 0]);
  const max = Math.max(1, ...per.map(([, n]) => n));
  const bars = $("#board-src");
  bars.replaceChildren(...per.map(([path, n]) => {
    const row = document.createElement("div"); row.className = "src-bar-row";
    const p = document.createElement("div"); p.className = "path"; p.textContent = path;
    const bar = document.createElement("div"); bar.className = "bar";
    bar.style.width = Math.max(4, Math.round(n * 100 / max)) + "%";
    const num = document.createElement("div"); num.className = "n"; num.textContent = String(n);
    row.append(p, bar, num);
    return row;
  }));
  if (!per.length) {
    const row = document.createElement("div"); row.className = "src-bar-row";
    row.textContent = t("noSources");
    bars.replaceChildren(row);
  }

  // last-14-day activity strip
  const byDay = new Map();
  for (const r of scoped) {
    const day = (r.ts || "").slice(0, 10);
    if (day) byDay.set(day, (byDay.get(day) || 0) + 1);
  }
  const days = [];
  const today = new Date();
  for (let i = 13; i >= 0; i--) {
    days.push(new Date(today - i * 86400000).toISOString().slice(0, 10));
  }
  const maxDay = Math.max(1, ...days.map((d) => byDay.get(d) || 0));
  const strip = $("#board-act");
  strip.replaceChildren(...days.map((day) => {
    const n = byDay.get(day) || 0;
    const bar = document.createElement("div");
    bar.className = n ? "day" : "empty";
    bar.style.height = n ? Math.max(3, Math.round(n * 100 / maxDay)) + "px" : "";
    bar.title = `${day}: ${n}`;
    return bar;
  }));
}

/* ---------- graph tab: force-directed wikilink map on a canvas ---------- */
let graphCache = null;            // {nodes, links} or null (fetch failed)
const graphSim = { running: false, nodes: [], links: [], raf: 0 };

async function graphBacklinks(source) {
  if (!graphCache) {
    try { graphCache = await api("/graph"); }
    catch (e) { return null; }     // no graph support: badge stays hidden
  }
  if (!graphCache || !graphCache.nodes) return null;
  const stem = source.split(/[\\/]/).pop().replace(/\.md$/i, "").toLowerCase();
  let n = 0;
  for (const [from, to] of graphCache.links || []) {
    if (from === source) continue;
    const t = to.split("/").pop().replace(/\.md$/i, "").toLowerCase();
    if (t === stem) n += 1;
  }
  return n;
}

$("#graph-reset").onclick = () => graphCache ? drawGraph(graphCache) : loadGraph();
function loadGraph() {
  api("/graph").then((g) => { graphCache = g;
    $("#graph-count").textContent = lang === "zh" ? (g.nodes.length+" 篇笔记 · "+g.links.length+" 条链接") : (g.nodes.length+" notes · "+g.links.length+" links");
    drawGraph(g || { nodes: [], links: [] }); })
    .catch(() => drawGraph({ nodes: [], links: [] }));
}

function drawGraph(g) {
  const canvas = $("#graph-canvas");
  const empty = $("#graph-empty");
  // size the canvas to its container once per draw (CSS shows it at 100%)
  const box = canvas.parentElement.getBoundingClientRect();
  if (box.width > 0) {
    canvas.width = Math.floor(box.width);
  }
  // Same basename in two dirs (docs/ and docs/en/): prefix the parent so the
  // canvas doesn't show two indistinguishable "01-hardware-limits" labels.
  const baseCount = new Map();
  for (const n of g.nodes || []) {
    const parts = String(n.path).replace(/\.md$/i, "").split(/[\\/]/).filter(Boolean);
    const base = parts.pop() || String(n.path);
    baseCount.set(base, (baseCount.get(base) || 0) + 1);
  }
  const labelFor = (path) => {
    const parts = String(path).replace(/\.md$/i, "").split(/[\\/]/).filter(Boolean);
    const base = parts.pop() || String(path);
    return baseCount.get(base) > 1 && parts.length
      ? parts[parts.length - 1] + "/" + base : base;
  };
  const nodes = (g.nodes || []).map((n) => ({
    path: n.path, chunks: n.chunks || 0,
    name: labelFor(n.path),
    x: 0,
    y: 0,
    vx: 0, vy: 0,
  }));
  for (const n of nodes) {
    n.x = canvas.width / 2 + (Math.random() - 0.5) * canvas.width * 0.5;
    n.y = canvas.height / 2 + (Math.random() - 0.5) * canvas.height * 0.5;
  }
  const byPath = new Map(nodes.map((n) => [n.path, n]));
  // Resolve unique path suffixes; ambiguous names stay visibly unresolved.
  const normalize = (path) => path.replace(/\\/g, "/").replace(/\.md$/i, "").toLowerCase();
  const targets = new Map();
  for (const n of nodes) {
    const parts = normalize(n.path).split("/").filter(Boolean);
    for (let i = 0; i < parts.length; i++) {
      const key = parts.slice(i).join("/");
      targets.set(key, targets.has(key) ? null : n);
    }
  }
  const resolveTarget = (target) => byPath.get(target)
    || targets.get(normalize(target).replace(/^\/+/g, ""));
  const ghost = (target) => {
    const name = target.split(/[\\/]/).pop();
    const g = { path: target, chunks: 0, name, ghost: true,
      x: canvas.width / 2 + (Math.random() - 0.5) * 200,
      y: canvas.height / 2 + (Math.random() - 0.5) * 160, vx: 0, vy: 0 };
    nodes.push(g); byPath.set(target, g);
    return g;
  };
  const links = (g.links || [])
    .map(([a, rawTarget]) => {
      const from = byPath.get(a);
      if (!from) return null;
      const to = resolveTarget(rawTarget) || byPath.get(rawTarget) || ghost(rawTarget);
      return from === to ? null : [from, to];
    })
    .filter(Boolean);
  // The hint covers both true emptiness and "nodes exist but nothing links
  // yet" — a bare grid of circles reads as broken without one line of why.
  empty.classList.toggle("hidden", nodes.length > 0 && links.length > 0);

  // Disconnected notes have no physical centre: give each a stable grid slot.
  const linked = new Set();
  links.forEach(([a, b]) => { linked.add(a); linked.add(b); });
  const islands = nodes.filter((n) => !linked.has(n));
  const columns = Math.max(1, Math.min(islands.length, Math.floor(canvas.width / 180)));
  const rows = Math.ceil(islands.length / columns);
  const graphHeight = linked.size ? Math.max(340, (globalThis.innerHeight || 720) - 240) : 0;
  canvas.height = Math.max(linked.size ? 380 : 160, graphHeight + rows * 92 + 48);
  canvas.style.height = `${canvas.height}px`;
  islands.forEach((n, i) => {
    n.isolated = true;
    n.x = n.fx = (i % columns + .5) * canvas.width / columns;
    n.y = n.fy = graphHeight + 46 + Math.floor(i / columns) * 92;
  });
  // Spread connected nodes deterministically; a reload should not shuffle notes.
  const connected = nodes.filter((n) => linked.has(n));
  connected.forEach((n, i) => {
    const angle = i * Math.PI * (3 - Math.sqrt(5));
    const radius = Math.sqrt((i + .5) / connected.length);
    n.x = canvas.width / 2 + Math.cos(angle) * radius * canvas.width * .35;
    n.y = graphHeight / 2 + Math.sin(angle) * radius * graphHeight * .35;
  });
  delete graphSim.picked;
  $("#graph-info").classList.add("hidden");

  graphSim.nodes = nodes; graphSim.links = links;
  cancelAnimationFrame(graphSim.raf);

  if (!nodes.length) {
    canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    return;
  }

  let ticks = 0;
  function step() {
    // Only connected nodes participate in the force simulation.
    for (let i = 0; i < connected.length; i++) {
      for (let j = i + 1; j < connected.length; j++) {
        const a = connected[i], b = connected[j];
        let dx = b.x - a.x, dy = b.y - a.y;
        let d2 = dx * dx + dy * dy || 1;
        if (d2 > 260 * 260) continue;
        const f = 2400 / d2;
        const d = Math.sqrt(d2);
        a.vx -= (dx / d) * f; a.vy -= (dy / d) * f;
        b.vx += (dx / d) * f; b.vy += (dy / d) * f;
      }
    }
    // springs along edges
    for (const [a, b] of links) {
      const dx = b.x - a.x, dy = b.y - a.y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = (d - 110) * 0.02;
      a.vx += (dx / d) * f; a.vy += (dy / d) * f;
      b.vx -= (dx / d) * f; b.vy -= (dy / d) * f;
    }
    for (const n of nodes) {
      // gentle pull to centre; pinned islands stronger
      const k = n.isolated ? 0.004 : 0.012;
      n.vx += (canvas.width / 2 - n.x) * k; n.vy += (graphHeight / 2 - n.y) * k;
      if (n.fx !== undefined) { n.x = n.fx; n.y = n.fy; n.vx = n.vy = 0; continue; }
      n.vx *= 0.85; n.vy *= 0.85;
      n.x = Math.max(30, Math.min(canvas.width - 30, n.x + n.vx));
      n.y = Math.max(26, Math.min(graphHeight - 40, n.y + n.vy));
    }
    render();
    ticks += 1;
    if (ticks < 300) graphSim.raf = requestAnimationFrame(step);
  }

  function render() {
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const style = getComputedStyle(document.documentElement);
    const line = style.getPropertyValue("--muted").trim() || "#7c8c82";
    const acc = style.getPropertyValue("--acc").trim() || "#007aff";
    const fg = style.getPropertyValue("--fg").trim() || "#111";
    const panel = style.getPropertyValue("--panel").trim() || "#fff";
    ctx.strokeStyle = line; ctx.globalAlpha = .38; ctx.lineWidth = 1;
    for (const [a, b] of links) {
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }
    ctx.globalAlpha = 1;
    const occupied = new Map();
    for (const n of nodes) {
      const r = 6 + Math.min(10, Math.sqrt(n.chunks) * 2);
      ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, 7);
      if (n.ghost) ctx.setLineDash([3, 3]);
      ctx.fillStyle = n.ghost ? "transparent"
        : n === graphSim.picked ? acc : panel;
      ctx.fill();
      ctx.strokeStyle = n.ghost ? line : acc; ctx.lineWidth = 1.8; ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = n.ghost ? style.getPropertyValue("--muted").trim() || "#999" : fg;
      ctx.font = "12px -apple-system, sans-serif";
      const maxLabel = Math.min(160, canvas.width - 24);
      let label = n.name;
      while (label.length > 1 && ctx.measureText(label).width > maxLabel) label = label.slice(0, -1);
      if (label !== n.name) label += "…";
      const labelX = Math.max(8, Math.min(n.x - ctx.measureText(label).width / 2,
        canvas.width - ctx.measureText(label).width - 8));
      const x2 = labelX + ctx.measureText(label).width, y = Math.min(canvas.height-6, n.y+r+18);
      const band = Math.floor(y/16);
      const overlaps = k => occupied.get(k)?.some(b => Math.abs(b.y-y)<16 && b.x<x2+5 && b.end>labelX-5);
      if (n === graphSim.picked || !(overlaps(band-1) || overlaps(band) || overlaps(band+1))) {
        ctx.fillText(label,labelX,y);
        if (!occupied.has(band)) occupied.set(band, []);
        occupied.get(band).push({x:labelX,end:x2,y});
      }
    }
  }

  render();
  if (connected.length) graphSim.raf = requestAnimationFrame(step);

  // click for the info panel; drag to rearrange (a dragged node stays put)
  canvas.onclick = (ev) => {
    const rect = canvas.getBoundingClientRect();
    const mx = (ev.clientX - rect.left) * (canvas.width / rect.width);
    const my = (ev.clientY - rect.top) * (canvas.height / rect.height);
    const hit = nodes.find((n) => {
      const r = 8 + Math.min(10, Math.sqrt(n.chunks) * 2);
      return (mx - n.x) ** 2 + (my - n.y) ** 2 <= r * r;
    });
    const info = $("#graph-info");
    if (!hit) { info.classList.add("hidden"); delete graphSim.picked; render(); return; }
    graphSim.picked = hit;
    const outs = links.filter(([a]) => a === hit).map(([, b]) => b);
    const ins = links.filter(([, b]) => b === hit).map(([a]) => a);
    const safe = (value) => String(value).replace(/[&<>"']/g, (ch) => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[ch]));
    const list = (title, items) => {
      if (!items.length) return "";
      return `<div class="path">${title}:</div><ul>${items.map((n) =>
        `<li>${safe(n.name)}</li>`).join("")}</ul>`;
    };
    info.innerHTML = `<h3>${safe(hit.name)}</h3>
      <div class="path">${safe(hit.path)}</div>
      <div>${hit.chunks} ${t("graphChunks")}</div>
      ${list(t("graphOut"), outs)}${list(t("graphIn"), ins)}`;
    const btn = document.createElement("button");
    btn.textContent = t("graphSearch");
    btn.addEventListener("click", () => {
      $("#q").value = hit.name;
      document.querySelector('nav button[data-tab="dash"]').click();
      $("#qbtn").click();
    });
    info.append(btn);
    info.classList.remove("hidden");
    render();
  };
  canvas.onmousedown = (ev) => {
    const rect = canvas.getBoundingClientRect();
    const mx = (ev.clientX - rect.left) * (canvas.width / rect.width);
    const my = (ev.clientY - rect.top) * (canvas.height / rect.height);
    const hit = nodes.find((n) => {
      const r = 8 + Math.min(10, Math.sqrt(n.chunks) * 2);
      return (mx - n.x) ** 2 + (my - n.y) ** 2 <= r * r;
    });
    if (!hit) return;
    const move = (e2) => {
      hit.x = (e2.clientX - rect.left) * (canvas.width / rect.width);
      hit.y = (e2.clientY - rect.top) * (canvas.height / rect.height);
      hit.fx = hit.x; hit.fy = hit.y;
      hit.vx = hit.vy = 0; render();
    };
    const up = () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
}

$("#board-range").addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-range]");
  if (!b) return;
  boardRange = b.dataset.range;
  document.querySelectorAll("#board-range button").forEach((x) =>
    x.classList.toggle("on", x === b));
  loadBoard();
});

/* ---------- queries: session browser (magpie-style) + classic table ----------
   The table is kept as a view so nobody's muscle memory breaks. The session
   view is the same rows, reshaped the way magpie reshapes agent sessions:
   segmented by who asked, searchable across what was asked, grouped by where
   the answer came from, paged per group, expanded one row at a time.

   Nothing here trusts query text as HTML — every user string goes through
   textContent. That matters more than usual: this is the page that records
   what people typed into an LLM.
*/
const Q_PAGE = 50;
let queryRows = [];
let qAgent = "";
let qNeedle = "";
let qMode = "sessions";
let qOpen = new Set();          // groups unfolded, by name
let qDetail = "";               // row index opened to its detail
let qDrawn = new Map();         // group name -> rows drawn
let qSelecting = false;
let qPicked = new Set();        // row indexes, stable within one fetch
let qSearchTimer = 0;

const qEl = (tag, cls, text) => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined && text !== null) el.textContent = String(text);
  return el;
};
const qNum = (v) => Math.round(Number(v) || 0);
const qAgo = (ts) => {
  const d = Date.now() - Date.parse(ts);
  if (!Number.isFinite(d)) return String(ts || "").slice(11, 19);
  if (d < 60e3) return "now";
  if (d < 3600e3) return `${Math.floor(d / 60e3)}m`;
  if (d < 86400e3) return `${Math.floor(d / 3600e3)}h`;
  return `${Math.floor(d / 86400e3)}d`;
};
const qLive = (ts) => Date.now() - Date.parse(ts) < 60e3;

// The top citation is "path > heading > chunk" on both backends. Grouping by
// its directory gives loci what magpie gets from a session's cwd: "what was I
// working on here?" — without adding any field to the log.
function qGroupOf(r) {
  const top = String(r.top || "").split(" > ")[0].trim();
  if (!top) return t("qNoSource");
  const i = Math.max(top.lastIndexOf("/"), top.lastIndexOf("\\"));
  return i > 0 ? top.slice(0, i) : t("qRoot");
}

function qFiltered() {
  const needle = qNeedle.trim().toLowerCase();
  return queryRows.filter((r) => {
    if (qAgent && String(r.label || "") !== qAgent) return false;
    if (!needle) return true;
    return [r.query, r.top, r.label, r.kind, r.role]
      .some((v) => String(v || "").toLowerCase().includes(needle));
  });
}

function qAgents() {
  const counts = new Map();
  for (const r of queryRows) {
    const name = String(r.label || "local");
    counts.set(name, (counts.get(name) || 0) + 1);
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

function qDrawAgents() {
  const segs = $("#q-agents");
  const pick = $("#q-agent-pick");
  const agents = qAgents();
  const make = (name, count) => {
    const on = qAgent === name;
    const b = qEl("button", "opt" + (on ? " on" : ""));
    b.type = "button";
    b.setAttribute("aria-pressed", String(on));
    b.append(qEl("span", "", name), qEl("em", "", String(count)));
    b.onclick = () => { qAgent = name; qOpen.clear(); qDetail = ""; drawSessions(); };
    return b;
  };
  segs.replaceChildren(make("", queryRows.length),
    ...agents.map(([name, count]) => make(name, count)));
  pick.replaceChildren(...[["", t("qAll") + " (" + queryRows.length + ")"],
    ...agents.map(([name, count]) => [name, `${name} (${count})`])]
    .map(([v, label]) => {
      const o = qEl("option", "", label);
      o.value = v;
      return o;
    }));
  pick.value = qAgent;
  // one list, two shapes: the segmented control where there is room
  segs.classList.toggle("hidden", agents.length > 5);
  pick.classList.toggle("hidden", agents.length <= 5);
}

function qRow(r, depth = 0) {
  const i = r._i;
  const wrap = qEl("div", "q-item" + (qDetail === String(i) ? " open" : ""));
  const row = qEl("div", "q-row");
  row.dataset.i = String(i);

  if (qSelecting) {
    const box = qEl("input", "q-check");
    box.type = "checkbox";
    box.checked = qPicked.has(String(i));
    box.setAttribute("aria-label", t("qSelect"));
    box.onclick = (e) => e.stopPropagation();
    box.onchange = () => {
      box.checked ? qPicked.add(String(i)) : qPicked.delete(String(i));
      qDrawBar();
    };
    row.append(box);
  }

  const who = qEl("div", "q-who");
  const title = qEl("div", "q-name", r.query || t("qNoSource"));
  title.title = String(r.query || "");
  who.append(title);
  const bits = [qAgo(r.ts), r.kind || "search", String(r.label || "local")];
  if (r.hits !== undefined) bits.push(`${r.hits} hit${Number(r.hits) === 1 ? "" : "s"}`);
  if (r.top) bits.push(String(r.top).split(" > ")[0]);
  const sub = qEl("div", "q-sub", bits.join(" · "));
  who.append(sub);
  if (qLive(r.ts)) who.append(qEl("span", "q-live", t("qLive")));
  row.append(who);

  const ms = qNum(r.ms);
  const spent = qEl("div", "q-spent" + (ms >= 1000 ? " slow" : ""),
                    ms >= 1000 ? `${ms} ${t("ms")} · ${t("qSlow")}` : `${ms} ${t("ms")}`);
  row.append(spent);

  const act = qEl("div", "q-act");
  const retry = qEl("button", "q-go", t("qRetry"));
  retry.type = "button";
  retry.title = String(r.query || "");
  retry.onclick = (e) => {
    e.stopPropagation();
    document.querySelector('nav button[data-tab="dash"]')?.click();
    setQueryMode("search");
    const box = $("#q");
    if (box) { box.value = String(r.query || ""); box.focus(); }
  };
  const copy = qEl("button", "q-copy", t("qCopy"));
  copy.type = "button";
  copy.onclick = async (e) => {
    e.stopPropagation();
    try { await navigator.clipboard.writeText(String(r.query || "")); } catch {}
    copy.textContent = "✓";
    setTimeout(() => { copy.textContent = t("qCopy"); }, 1200);
  };
  act.append(retry, copy);
  row.append(act);

  row.onclick = () => {
    if (window.getSelection()?.toString()) return;
    qDetail = qDetail === String(i) ? "" : String(i);
    drawSessions();
  };
  wrap.append(row);
  if (qDetail === String(i)) wrap.append(qDetailOf(r));
  return wrap;
}

function qDetailOf(r) {
  const box = qEl("div", "q-detail");
  box.append(qEl("p", "q-summary", t("qDetail", r)));
  const dl = qEl("dl");
  for (const [k, v] of [
    [t("thTime"), r.ts], [t("thWho"), r.label], [t("thRole"), r.role],
    [t("thKind"), r.kind], [t("thHits"), r.hits],
    [t("thMs"), `${qNum(r.ms)} ${t("ms")}`], [t("thTop"), r.top || "—"],
  ]) {
    dl.append(qEl("dt", "", k), qEl("dd", "", v === undefined || v === "" ? "—" : v));
  }
  box.append(dl);
  return box;
}

function qDrawBar() {
  document.querySelector(".q-bar")?.remove();
  if (!qSelecting) return;
  const bar = qEl("div", "q-bar");
  bar.append(qEl("span", "q-count", t("qSelected", qPicked.size)));
  const grow = qEl("span", "grow");
  const done = qEl("button", "text", t("qDone"));
  done.onclick = () => { qSelecting = false; qPicked.clear(); drawSessions(); };
  const exp = qEl("button", "", t("qExport"));
  exp.disabled = !qPicked.size;
  exp.onclick = () => {
    const rows = queryRows.filter((r) => qPicked.has(String(r._i)));
    const body = rows.map((r) => JSON.stringify({
      ts: r.ts, label: r.label, role: r.role, kind: r.kind,
      query: r.query, hits: r.hits, top: r.top, ms: r.ms,
    })).join("\n") + "\n";
    const url = URL.createObjectURL(new Blob([body], { type: "application/jsonl" }));
    const a = qEl("a");
    a.href = url;
    a.download = "loci-queries.jsonl";
    a.click();
    URL.revokeObjectURL(url);
  };
  bar.append(grow, done, exp);
  $("#q-sessions").prepend(bar);
}

function drawSessions() {
  const host = $("#q-sessions");
  qDrawAgents();
  $("#q-select").textContent = qSelecting ? t("qDone") : t("qSelect");
  $("#q-select").classList.toggle("on", qSelecting);
  $("#q-export").classList.toggle("hidden", !qSelecting);

  const rows = qFiltered();
  if (!rows.length) {
    host.replaceChildren(qEl("p", "muted", queryRows.length ? t("qEmptySearch") : t("noQueries")));
    qDrawBar();
    return;
  }

  const groups = new Map();
  for (const r of rows) {
    const key = qGroupOf(r);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(r);
  }
  const order = [...groups.entries()].sort(
    (a, b) => String(b[1][0].ts).localeCompare(String(a[1][0].ts)));

  const tree = qEl("div", "q-tree");
  for (const [key, items] of order) {
    const g = qEl("div", "q-group");
    const head = qEl("div", "q-folder");
    const open = qOpen.has(key);
    const fold = qEl("button", "fold", open ? "▾" : "▸");
    fold.type = "button";
    fold.onclick = () => {
      open ? qOpen.delete(key) : qOpen.add(key);
      drawSessions();
    };
    const words = qEl("div", "q-fwords");
    const line = qEl("div", "q-fline");
    line.append(qEl("span", "name", key));
    const latest = qEl("span", "q-latest", String(items[0].query || "").slice(0, 80));
    const when = qEl("span", "q-when", qAgo(items[0].ts));
    words.append(line, latest);
    head.append(fold, words, qEl("span", "note", String(items.length)), when);
    g.append(head);

    if (open) {
      const shown = qDrawn.get(key) || Q_PAGE;
      for (const r of items.slice(0, shown)) g.append(qRow(r));
      if (items.length > shown) {
        const more = qEl("button", "q-more", t("qMore", items.length - shown));
        more.onclick = () => { qDrawn.set(key, shown + Q_PAGE); drawSessions(); };
        g.append(more);
      }
    }
    tree.append(g);
  }
  host.replaceChildren(tree);
  qDrawBar();
}

async function loadQueries() {
  const { queries } = await api("/queries?limit=500");
  queryRows = (queries || []).map((r, i) => ({ ...r, _i: i }));
  qPicked.clear();
  qDetail = "";
  // a new fetch renumbers rows; keep groups the user unfolded
  $("#queries-count").textContent = queryRows.length ? t("queryTotal", queryRows.length) : "";
  $("#queries-hint").classList.toggle("hidden", queryRows.length > 0);
  $("#queries-hint").textContent = t("noQueries");

  const cell = (v) => qEl("td", "", v === undefined || v === null ? "" : v);
  const tbody = $("#queries-table tbody");
  tbody.replaceChildren(...queryRows.map((r) => {
    const tr = qEl("tr");
    tr.append(cell(r.ts), cell(r.label), cell(r.kind), cell(r.query));
    const hits = cell(String(r.hits));
    hits.className = r.hits ? "" : "danger";
    tr.append(hits, cell(r.top || "—"), cell(`${qNum(r.ms)} ${t("ms")}`));
    return tr;
  }));
  if (!queryRows.length) {
    const tr = qEl("tr");
    const td = cell(t("noQueries"));
    td.colSpan = 7;
    td.className = "muted";
    tr.append(td);
    tbody.replaceChildren(tr);
  }
  drawSessions();
}

document.querySelectorAll("[data-qview]").forEach((b) =>
  b.addEventListener("click", () => {
    document.querySelectorAll("[data-qview]").forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    qMode = b.dataset.qview;
    $("#q-sessions").classList.toggle("hidden", qMode !== "sessions");
    $("#q-table-view").classList.toggle("hidden", qMode !== "table");
  }));

$("#q-filter").addEventListener("input", (e) => {
  clearTimeout(qSearchTimer);
  const value = e.target.value;
  qSearchTimer = setTimeout(() => {
    qNeedle = value;
    qDrawn.clear();
    drawSessions();
  }, 200);
});
$("#q-filter").addEventListener("keydown", (e) => {
  if (e.key === "Escape" && e.target.value) {
    e.stopPropagation();
    e.target.value = "";
    qNeedle = "";
    qDrawn.clear();
    drawSessions();
  }
});
$("#q-agent-pick").addEventListener("change", (e) => {
  qAgent = e.target.value;
  qOpen.clear();
  drawSessions();
});
$("#q-select").addEventListener("click", () => {
  qSelecting = !qSelecting;
  if (!qSelecting) qPicked.clear();
  drawSessions();
});

$("#queries-refresh").addEventListener("click", loadQueries);
/* ---------- boot ---------- */
$("#login-btn").addEventListener("click", trySignIn);
$("#token").addEventListener("keydown", (e) => e.key === "Enter" && trySignIn());
$("#qbtn").addEventListener("click", () => { setQueryMode("search"); runQuery(); });
$("#askbtn").addEventListener("click", runQuery);
$("#q").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); runQuery(); }
});
$("#ask").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); runQuery(); }
});
$("#mem-new").addEventListener("click", newMemory);
$("#mem-save").addEventListener("click", saveMemory);
$("#mem-del").addEventListener("click", deleteMemory);
$("#mem-filter").addEventListener("change", loadMemories);
$("#ingest-btn").addEventListener("click", runIngest);
$("#summarize-btn").addEventListener("click", runSummarize);

async function boot() {
  applyI18n();
  try {
    const h = await api("/health");
    me = h.me || null;
    $("#who").textContent = me?.label==="local" ? (lang==="zh"?"本地连接":"Local connection") : me ? `${me.label} · ${me.role}` : "";
    if (h.version) $("#ver").textContent = `v${h.version}`;
    modelAvailable = h.workspace_ai;
    $("#askbtn").disabled = modelAvailable === false;
    workspace.setup(h);
    refreshActiveTab();
  } catch (e) { /* login overlay shown on 401; other errors surface inline */ }
}

applyI18n();
boot();

// Resize the drawing coordinates too, not only the CSS-scaled bitmap.
let graphResizeFrame = 0;
new ResizeObserver(() => {
  cancelAnimationFrame(graphResizeFrame);
  graphResizeFrame = requestAnimationFrame(() => {
    if (!$("#tab-graph").classList.contains("hidden") && graphCache) {
      const width = Math.floor($("#graph-canvas").parentElement.getBoundingClientRect().width);
      if (width > 0) drawGraph(graphCache);
    }
  });
}).observe($("main"));
