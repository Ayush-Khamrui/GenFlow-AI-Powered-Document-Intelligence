"use strict";
const el = id => document.getElementById(id);
let token = "", total = 0;
const sample = `[12/03/2026, 09:10:00] Mira: The design review is in Studio B on Friday at 10 am. #Atlas
[12/03/2026, 09:12:00] Jay: I'll bring the prototypes. #Atlas
[12/03/2026, 09:15:00] Mira: The launch budget is 8200 rupees.`;

async function api(path, method = "GET", body, type = "application/json") {
  const response = await fetch("/api/" + path, {
    method, body, headers: {Authorization: "Bearer " + token, "Content-Type": type},
    signal: AbortSignal.timeout(200000)
  });
  const data = await response.json();
  if (!response.ok) throw Error(typeof data.detail === "string" ? data.detail : "Check your input.");
  return data;
}
async function run(task) {
  const controls = document.querySelectorAll("button,input,select");
  controls.forEach(c => c.disabled = true);
  el("notice").textContent = "Working…";
  try {
    await task();
    el("notice").textContent = "";
  } catch (e) {
    el("notice").textContent = e.message;
  } finally {
    controls.forEach(c => c.disabled = false);
  }
}
function update(n, name) {
  total = n;
  el("count").textContent = n ? name + " · " + n.toLocaleString() + (name === "WhatsApp export" ? " messages" : n === 1 ? " passage" : " passages") + " indexed" : "Import a source";
  el("clear").hidden = el("ask").hidden = !n;
  el("demo").hidden = !!n;
  el("results").replaceChildren();
  el("question").value = "";
}
el("unlock").onsubmit = event => {
  event.preventDefault();
  run(async () => {
    token = el("key").value.trim();
    const status = await api("chat");
    el("key").value = "";
    el("login").hidden = true;
    el("work").hidden = el("lock").hidden = false;
    el("mode").textContent = status.model ? "Quote selection · " + status.model : "Keyword search";
    update(status.total,status.name);
  });
};
el("lock").onclick = () => location.reload();
el("choose").onclick = () => el("file").click();
function upload(body,type="text/plain") {
  if (total && !confirm("Replace the current source in this workspace?")) return;
  run(async () => {
    const data = await api("chat","POST",body,type);
    update(data.total,data.name);
  });
}
el("file").onchange = event => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  const types = new Map([["pdf","application/pdf"],["docx","application/vnd.openxmlformats-officedocument.wordprocessingml.document"],["txt","text/plain"]]);
  const type = types.get(file.name.split(".").pop().toLowerCase());
  if (!type || file.size > 5242880) {
    el("notice").textContent = "Choose a PDF, DOCX or WhatsApp TXT up to 5 MiB.";
    return;
  }
  upload(file,type);
};
el("demo").onclick = () => upload(sample);
el("clear").onclick = () => {
  if (confirm("Delete the indexed source in this workspace?"))
    run(async () => update((await api("chat","DELETE")).total));
};
function add(parent, tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  parent.append(element);
  return element;
}
el("ask").onsubmit = event => {
  event.preventDefault();
  const results = el("results");
  results.replaceChildren();
  run(async () => {
    const data = await api("ask","POST",JSON.stringify({question:el("question").value,mode:el("strategy").value}));
    const labels = {keyword:"Keyword matches", hybrid:"Hybrid search", graph:"Graph connections", agent:"Agent investigation"};
    add(results,"div",labels[data.strategy]).className="eyebrow";
    const count = channel => data.sources.filter(h => h.matched_by.includes(channel)).length;
    const links = data.sources.filter(h => h.path);
    if (data.strategy !== "keyword") {
      const vector = data.trace.includes("vectors_unavailable") ? "vectors unavailable" :
        data.trace.includes("vectors_disabled") ? "vectors disabled" : count("vector")+" vector matches";
      add(results,"small",count("keyword")+" keyword matches · "+vector+" among displayed sources");
    }
    if (data.strategy === "agent") {
      const action = data.trace.find(s => s.startsWith("agent:"));
      const actions = {"agent:finish":"Kept the initial search results.",
        "agent:graph":"Followed links between excerpts.",
        "agent:refine":data.follow_up ? "Searched again for “"+data.follow_up+"”." : "Kept the initial query."};
      add(results,"p",actions[action] || "Planner unavailable. Used the initial search results.");
    }
    if (data.trace.includes("graph")) {
      const panel=add(results,"div","");
      panel.className="card";
      add(panel,"strong",links.length ? "How the excerpts connect" : "No additional linked excerpts found");
      for (const h of links) {
        const parent=data.sources.find(x => x.id===h.path.from_message);
        const via=h.path.via.replace(/^section:/,"").replace(/^topic:/,"#").replace(/^person:/,"");
        add(panel,"small","Excerpt "+parent.id+" → "+via+" → Excerpt "+h.id);
        add(panel,"div",h.body.split("\n")[0].slice(0,110));
      }
    }
    const evidence = data.evidence || (data.citation ? [data] : []);
    if (!evidence.length) add(results,"h2",data.answer);
    for (const item of evidence) {
      add(results,"small","Exact quote · Source "+item.citation+" · "+data.sources[item.citation-1].stamp);
      add(results,"h2",item.answer);
    }
    data.sources.forEach((msg,i) => {
      const card = add(results,"article","");
      if (evidence.some(e => e.citation===i+1)) card.className = "selected";
      add(card,"strong", (i+1)+" · "+msg.sender);
      add(card,"small",msg.stamp+" · Excerpt "+msg.id);
      const body=add(card,"p","");
      if(data.terms) {
        for(const part of msg.body.split(/([\p{L}\p{N}]+)/u)) {
          if(data.terms.includes(part.toLowerCase())) add(body,"mark",part);
          else body.append(part);
        }
      } else body.textContent=msg.body;
      const ranks=Object.entries(msg.ranks).map(([name,rank])=>name+" rank "+rank);
      if(msg.path) ranks.push("Linked from excerpt "+msg.path.from_message);
      add(card,"small",ranks.join(" · "));
    });
  });
};
el("strategy").onchange = () => {
  if (el("results").childElementCount && el("question").value.trim()) el("ask").requestSubmit();
  else el("results").replaceChildren();
};
el("question").oninput = () => el("results").replaceChildren();
