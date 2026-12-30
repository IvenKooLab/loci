/* Shared by the browser and Tauri. Only explicit saves create Markdown. */
const workspace = (() => {
  const tr = (zh, en) => lang === "zh" ? zh : en;
  const spaces = ["dev", "creator", "personal"];
  const groups = [["decision", "agent", "github"], ["clip", "score", "article"], ["reading", "plan", "longterm"]];
  const labels = {
    dev:["开发者","Developer"], creator:["内容创作者","Creator"], personal:["个人知识","Personal"],
    decision:["项目决策","Decision"], agent:["代码助手记忆","Agent notes"], github:["GitHub 动态","GitHub activity"],
    clip:["采集素材","Capture"], score:["选题评分","Rate a topic"], article:["生成初稿","Draft article"],
    reading:["读书笔记","Reading notes"], plan:["学习计划","Study plan"], longterm:["长期记忆","Long-term note"],
    search:["搜索知识库","Search library"], ask:["AI 问答","Ask AI"]
  };
  const label = key => tr(...labels[key]);
  const icons = {
    decision:"M5 3h14v18H5z M8 8h8 M8 12h5 M8 16l2 2 5-5",
    agent:"M4 7h16v12H4z M12 3v4 M9 12v2 M15 12v2 M1 11v4 M23 11v4",
    github:"M6 7v10 M18 7v2q0 4-6 4t-6 4 M6 7a2 2 0 1 1 0-4 2 2 0 1 1 0 4 M18 7a2 2 0 1 1 0-4 2 2 0 1 1 0 4 M6 21a2 2 0 1 1 0-4 2 2 0 1 1 0 4",
    clip:"M9 14l6-6 M7 10l-3 3a5 5 0 0 0 7 7l3-3 M17 14l3-3a5 5 0 0 0-7-7L7 7",
    score:"M4 20V10h3v10z M11 20V4h3v16z M18 20v-7h3v7z",
    article:"M4 17L17 4l3 3L7 20H4z M14 7l3 3 M12 20h8",
    reading:"M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
    plan:"M3 5h18v16H3z M3 10h18 M8 3v4 M16 3v4 M8 15l3 3 5-5",
    longterm:"M6 3h12v18l-6-4-6 4z",
    search:"M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6",
    ask:"M12 2q1 9 10 10-9 1-10 10-1-9-10-10 9-1 10-10"
  };
  function icon(key) {
    const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns,"svg");
    svg.setAttribute("viewBox","0 0 24 24");
    const path = document.createElementNS(ns,"path");
    path.setAttribute("d",icons[key]);
    svg.append(path);
    return svg;
  }
  function button(text, action, cls="ws-quiet") {
    const b = el("button",cls,text);
    b.type = "button";
    b.onclick = action;
    return b;
  }
  const go = tab => document.querySelector('nav [data-tab="'+tab+'"]').click();
  let space = spaces.includes(localStorage.getItem("loci.space")) ? localStorage.getItem("loci.space") : "dev";
  let active = "", generation = 0, panelId = 0, ai = false, filter = "space", limit = 8;
  const drafts = new Map();
  const group = () => groups[spaces.indexOf(space)];
  const prefix = key => "["+key+"] ";
  const typeOf = note => groups.flat().find(k => note.title?.startsWith(prefix(k)));
  function setup(health) {
    ai = !!health.workspace_ai;
    $("#global-find").onclick = () => { go("dash"); setQueryMode("search"); $("#q").focus(); };
    document.addEventListener("keydown", shortcut);
  }
  function shortcut(e) {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase()==="k" && $("#login").classList.contains("hidden")) {
      e.preventDefault(); $("#global-find").click();
    }
  }
  function translate() {
    $("#global-find span").textContent = tr("搜索知识库","Search library");
    $("#global-find kbd").textContent = /Mac/.test(navigator.platform) ? "⌘ K" : "Ctrl K";
    document.querySelectorAll("nav [data-tab]").forEach(b=>b.title=b.textContent.trim());
  }
  function open() {
    const tabs = $("#space-tabs"), actions = $("#space-actions"), hero = $("#space-hero");
    $("#tab-studio").dataset.space = space;
    tabs.replaceChildren(...spaces.map(s=>button(label(s),()=>{
      if (space===s) return;
      space=s; active=""; filter="space"; limit=8;
      localStorage.setItem("loci.space",s); open();
    },s===space?"ws-selected":"ws-quiet")));
    hero.replaceChildren(el("h2","",tr("新建记录","New entry")));
    actions.replaceChildren(...group().map(k=>{
      const b=button("",()=>{
        panel(k);
        if(matchMedia("(max-width:820px)").matches)$("#space-side").scrollIntoView();
        $("#space-side input")?.focus({preventScroll:true});
      },"ws-action");
      b.dataset.action=k; b.append(icon(k),el("span","",label(k)),el("span","ws-plus","+"));return b;
    }));
    panel(active || group()[0]);
    feed();
  }

  async function feed() {
    const id=++generation, box=$("#space-feed");
    const head=el("div","ws-line"), list=el("div","ws-list");
    head.append(...["space","all"].map((s,i)=>button(i?tr("全部记忆","All notes"):tr("本工作台","This space"),()=>{
      filter=s;limit=8;feed();
    },filter===s?"ws-selected":"ws-quiet")));
    head.append(button(tr("管理 →","Manage →"),()=>go("mem")));
    box.replaceChildren(head,list);
    list.textContent=tr("正在读取…","Loading…");
    try {
      const {memories}=await api("/memories");
      if(id!==generation)return;
      const notes=memories.filter(m=>filter==="all" || group().includes(typeOf(m)) || (space==="dev" && m.harness))
        .sort((a,b)=>String(b.mtime).localeCompare(String(a.mtime)));
      head.children[filter==="all"?1:0].append(el("span","ws-count",notes.length));
      list.replaceChildren();
      if(!notes.length){
        const empty=el("div","ws-empty");
        empty.append(icon(group()[0]),el("b","",tr("还没有工作台笔记","No workspace notes yet")),
          el("p","",tr("选择上方工具创建第一条，或查看已有记忆。","Use a tool above or browse your existing notes.")),
          button(tr("浏览全部记忆","Browse all notes"),()=>{filter="all";feed();}));
        list.append(empty);
      }
      for(const m of notes.slice(0,limit)){
        const k=typeOf(m);
        const row=button("",async()=>{
          try {
            const {text}=await api("/memory?name="+encodeURIComponent(m.name));
            if(id===generation){
              panel("read",{text,title:m.title||m.name,name:m.name});
              if(matchMedia("(max-width:820px)").matches)$("#space-side").scrollIntoView();
            }
          } catch(e){ row.append(el("small","danger",e.message)); }
        },"ws-note");
        row.append(icon(k||"reading"),el("span","",k?m.title.slice(prefix(k).length):m.title||m.name),
          el("small","",k?label(k):m.harness||t("optShared")),el("time","",String(m.mtime).slice(0,10)));
        list.append(row);
      }
      if(notes.length>limit) list.append(button(tr("显示更多","Show more"),()=>{limit+=12;feed();}));
    } catch(e) {list.textContent=e.message;}
  }

  const post=(path,data)=>api(path,{method:"POST",body:JSON.stringify(data)});
  let currentNote;
  function panel(key,note=currentNote) {
    active=key;
    const id=++panelId, side=$("#space-side"), bar=el("div","ws-line"), form=el("form","ws-form");
    const status=el("div","ws-status");
    status.setAttribute("role","status");
    side.replaceChildren(bar,form,status);side.scrollTop=0;
    const primary=group().includes(key)?key:group()[0];
    for(const k of [primary,"search","ask"]) {
      const tab=button(k===primary?tr("笔记","Note"):label(k),()=>panel(k),k===key||key==="read"&&k===primary?"ws-selected":"ws-quiet");
      tab.prepend(icon(k===primary?"article":k));
      bar.append(tab);
    }
    document.querySelectorAll(".ws-action").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.action===key)));

    const slot=space+"/"+key;
    if(!drafts.has(slot)) drafts.set(slot,{});
    const d=drafts.get(slot);
    const hint=text=>form.append(el("small","",text));
    function field(name,title,placeholder="",multi=false,initial="") {
      const wrap=el("label","",title), input=el(multi?"textarea":"input");
      input.name=name; input.placeholder=placeholder;
      input.value=d[name]??initial;
      input.oninput=()=>{d[name]=input.value;};
      wrap.append(input); form.append(wrap); return input;
    }
    function submit(title,fn) {
      const b=el("button","ws-submit",title);
      b.type="submit";form.append(b);
      form.onsubmit=async e=>{
        e.preventDefault();
        if(b.disabled)return;
        b.disabled=true;status.textContent="…";
        try {await fn();} catch(err){status.textContent=err.message;}
        finally { b.disabled=false; }
      };
      return b;
    }
    if(key==="read"){
      currentNote=note;
      const title=note.title.replace(/^\[\w+\] /,"");
      const raw=note.text.replace(/^---\r?\n[\s\S]*?\r?\n---\s*/,"");
      const body=(raw.startsWith("# "+note.title+"\n")?raw.slice(note.title.length+3):raw).trim();
      form.append(el("b","",title),el("div","ws-body",body));
      const next={creator:["score","article"],personal:["plan","longterm"],dev:["decision","agent"]};
      for(const target of next[space]){
        form.append(button("→ "+label(target),()=>{
          const dest=space+"/"+target;
          if(Object.values(drafts.get(dest)||{}).some(Boolean) && !confirm(tr("替换该工具中未保存的草稿？","Replace the unsaved draft in this tool?")))return;
          drafts.set(dest,{title,body});panel(target);
        }));
      }
      form.append(button(tr("打开原文","Open note"),async()=>{go("mem");await openMemory(note.name);}));
      return;
    }
    if(key==="search"||key==="ask"){
      if(key==="ask"&&!ai){
        hint(tr("当前服务未启用模型。可先搜索原文，或连接配置了语言模型的 loci 服务。","No model on this service. Search locally or connect to a model-enabled loci server."));
        form.append(button(label("search"),()=>panel("search")));return;
      }
      if(key==="ask")hint(tr("提问和检索片段将提交给已配置的模型。","The configured model receives the question and retrieved passages."));
      const q=field("query",label(key));q.required=true;
      const out=el("div","ws-body",d.result||"");
      submit(label(key),async()=>{
        const res=await (key==="ask"?post("/ask",{question:q.value}):post("/search",{query:q.value}));
        d.result=out.textContent=res.hits?.length?res.hits.map(h=>[h.source,h.section,h.text].filter(Boolean).join("\n")).join("\n\n"):res.result||tr("没有结果","No results");
        status.textContent="";
      });
      form.append(out);q.focus();return;
    }
    const heading=el("h2","ws-heading",label(key));
    heading.prepend(icon(key));form.append(heading);
    const names=tr(["项目 · 决策","助手 · 项目","公开仓库","素材标题","选题","文章标题","书名 · 章节","学习目标","记忆标题"],
      ["Project · decision","Agent · project","Public repository","Source title","Topic","Headline","Book · chapter","Learning goal","Title"]);
    const index=groups.flat().indexOf(key);
    const title=field("title",names[index],key==="github"?"owner/repo":tr("输入标题","Enter title"));
    title.maxLength=65;title.required=true;
    if(key==="github"){
      hint(tr("点击后直接请求 GitHub 公共 API，只发送仓库路径，不使用登录凭据。","Fetch public events directly from GitHub without credentials."));
      form.append(button(tr("读取最近动态","Fetch recent events"),async e=>{
        const repo=title.value.trim(),b=e.currentTarget;
        if(!/^[\w-]+\/[\w.-]+$/.test(repo)||/\/\.{1,2}$/.test(repo)){
          status.textContent=tr("请输入 owner/repo","Enter owner/repo");return;
        }
        b.disabled=true;status.textContent="…";
        try{
          const res=await fetch("https://api.github.com/repos/"+repo+"/events?per_page=8",{credentials:"omit",referrerPolicy:"no-referrer",redirect:"error"});
          if(!res.ok)throw Error("GitHub HTTP "+res.status);
          const rows=await res.json();
          if(id!==panelId||repo!==title.value.trim())return;
          if(!rows.length){status.textContent=tr("没有公开动态","No public events");return;}
          setBody(rows.map(r=>"- "+r.created_at.slice(0,10)+" · "+r.actor.login+" · "+r.type+" "+(r.payload?.pull_request?.title||r.payload?.issue?.title||r.payload?.ref||"")).join("\n"));
          status.textContent="";
        }catch(err){status.textContent=err.message;}
        finally{b.disabled=false;}
      }));
    }
    if(key==="agent")form.append(button(tr("查看已连接的代码助手 →","View connected agents →"),()=>go("board")));
    const source=key==="clip"?field("source",tr("出处","Source"),tr("网址、刊物或作者","URL, publication or author")):null;
    const prompts=tr(["背景、备选方案、最终选择及原因","希望代码助手下次记住的约定","读取后可编辑再保存","粘贴资讯原文或摘录","读者需求、证据与切入角度","粘贴素材或从已保存的笔记转入","摘录、页码和自己的理解","每行一个学习主题或资源","偏好、事实及适用范围"],
      ["Context, alternatives, choice and rationale","Conventions for future sessions","Fetch and edit before saving","Paste source text or highlights","Audience, evidence and angle","Paste material or start from a note","Quotes, pages and reflections","One topic or resource per line","Preferences, facts and scope"]);
    const body=field("body",tr("内容","Content"),prompts[index],true);
    body.required=key!=="score";
    function setBody(value){d.body=body.value=value;}
    let content=()=>body.value.trim();
    if(source)content=()=>body.value.trim()+(source.value.trim()?"\n\n"+tr("出处","Source")+" · "+source.value.trim():"");
    if(source){
      const file=field("rss",tr("导入本地 RSS / Atom","Import local RSS / Atom"));
      file.type="file"; file.accept=".xml,.rss,.atom"; file.oninput=null;
      file.onchange=async()=>{
        const f=file.files[0];
        if(!f)return;
        if(f.size>2000000){status.textContent=tr("文件超过 2 MB","File exceeds 2 MB");return;}
        try{
          const xml=await f.text();
          if(/<!DOCTYPE/i.test(xml))throw Error("DOCTYPE");
          const doc=new DOMParser().parseFromString(xml,"application/xml");
          const items=Array.from(doc.querySelectorAll("item,entry")).slice(0,20);
          if(!items.length||doc.querySelector("parsererror"))throw Error("RSS / Atom");
          const rows=items.map(item=>{
            const link=item.querySelector("link");
            return [item.querySelector("title")?.textContent,link?.getAttribute("href")||link?.textContent,
              item.querySelector("description,summary")?.textContent?.replace(/<[^>]*>/g,"").slice(0,500)].filter(Boolean).join(" · ");
          });
          if(id!==panelId)return;
          if(!title.value) d.title=title.value=(doc.querySelector("title")?.textContent||f.name).trim().slice(0,65);
          setBody([body.value,...rows].filter(Boolean).join("\n\n"));
          status.textContent=tr("已导入 ","Imported ")+rows.length+tr(" 条，最多 20 条"," entries, up to 20");
        }catch(err){status.textContent=tr("无法解析订阅文件 ","Invalid feed ")+err.message;}
      };
    }
    if(key==="score"){
      const criteria=tr(["读者需求","证据质量","差异性","时效性","可执行性"],["Demand","Evidence","Originality","Timeliness","Feasibility"]);
      const weights=[30,25,20,15,10], total=el("b","ws-total");
      const ratings=criteria.map((c,i)=>{
        const x=field("rate"+i,c+" · "+weights[i]+"%","",false,"3");
        x.type="range";x.min=1;x.max=5;
        const n=el("span","",x.value);x.after(n);
        x.addEventListener("input",()=>{n.textContent=x.value;update();});
        return x;
      });
      function update(){total.textContent=tr("自评 ","Rating ")+ratings.reduce((s,r,i)=>s+r.value*weights[i]/5,0)+" / 100";}
      update();form.append(total);
      content=()=>[total.textContent,...ratings.map((r,i)=>criteria[i]+" ("+weights[i]+"%) "+r.value+"/5"),"",body.value].join("\n");
    }
    if(key==="plan"||key==="article"){
      hint(key==="plan"?tr("按行生成从今天开始的每日任务。","One task per line starting today."):tr("离线按段落整理为 Markdown 初稿，请核对引文。","Local Markdown draft from paragraphs. Verify quotes."));
      form.append(button(key==="plan"?tr("安排日期","Schedule tasks"):tr("整理成初稿","Build draft"),()=>{
        if(!form.reportValidity()||!body.value.trim())return;
        const lines=body.value.trim().split(/\n+/).filter(s=>s.trim());
        if(key==="plan"){
          setBody(lines.map((s,i)=>{
            const dt=new Date();dt.setDate(dt.getDate()+i);
            return "- [ ] "+dt.toLocaleDateString("sv-SE")+" "+s.replace(/^- \[[ x]\] \d{4}-\d\d-\d\d /,"");
          }).join("\n"));
        }else{
          const refs=lines.filter(s=>/^(出处|Source) · /.test(s));
          const parts=lines.filter(s=>!refs.includes(s));
          setBody([parts.shift(),...parts.map((s,i)=>"## "+(i+1)+" · "+s.split(/[。！？.!?]/)[0].slice(0,32)+"\n\n"+s),...refs].join("\n\n"));
        }
      },"ws-selected"));
    }
    if(key==="article"&&ai&&isEditor()){
      const preview=el("div","ws-body");
      form.append(button(tr("发送标题和素材给已配置模型生成","Send title and material to configured model"),async e=>{
        if(!form.reportValidity())return;
        const b=e.currentTarget;
        b.disabled=true;status.textContent="…";
        try{
          const {result}=await post("/draft",{text:title.value+"\n\n"+body.value});
          if(!result?.trim())throw Error(tr("模型未返回正文","Empty draft"));
          preview.replaceChildren(el("div","",result),button(tr("替换编辑区正文","Replace editor text"),()=>{
            setBody(result);preview.replaceChildren();
          },"ws-selected"));
          status.textContent="";
        }catch(err){status.textContent=err.message;}
        finally{b.disabled=false;}
      }),preview);
    }
    if(!isEditor()){hint(tr("当前为只读模式","Read-only access"));return;}
    submit(tr("保存到记忆","Save to memory"),async()=>{
      const text=content();
      if(!title.value.trim()||!text||(body.required&&!body.value.trim()))throw Error(tr("请补全标题与内容","Enter title and content"));
      const snapshot=JSON.stringify(d);
      const res=await post("/memory",{title:prefix(key)+title.value.trim(),text});
      if(snapshot===JSON.stringify(d)&&drafts.get(slot)===d)drafts.delete(slot);
      feed();
      if(id!==panelId)return;
      if(!drafts.has(slot))panel(key);
      $("#space-side .ws-status").textContent=res.indexed===false?tr("已保存，索引待更新","Saved, indexing pending"):tr("已保存到记忆","Saved to memory");
    });
    hint(tr("仅保存后写入 Markdown。关闭窗口会丢失草稿。","Save to write Markdown. Drafts expire on close."));
  }
  return {setup,translate,open};
})();
