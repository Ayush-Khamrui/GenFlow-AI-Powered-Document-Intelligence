"use strict";
const el = id => document.getElementById(id);
let token = "", total = 0;
const sample = `[12/03/2026, 09:10:00] Mira: The design review is in Studio B on Friday at 10 am. #Atlas
[12/03/2026, 09:12:00] Jay: I'll bring the prototypes. #Atlas
[12/03/2026, 09:15:00] Mira: The launch budget is 8200 rupees.`;

async function api(path, method = "GET", body, type = "application/json") {
  const response = await fetch("/api/" + path, {
    method, body, headers: {Authorization: "Bearer " + token, "Content-Type": type},
    signal: AbortSignal.timeout(125000)
  });
  const data = await response.json();
  if (!response.ok) throw Error(typeof data.detail === "string" ? data.detail : "Check your input.");
  return data;
}
async function run(task) {
  const controls = document.querySelectorAll("button,input");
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
    add(results,"small",data.trace.join(" → "));
    if (data.citation) add(results,"small","Exact quote · Source " + data.citation);
    add(results,"h2",data.answer);
    data.sources.forEach((msg,i) => {
      const card = add(results,"article","");
      if (data.citation === i+1) card.className = "selected";
      add(card,"strong", (i+1)+" · "+msg.sender);
      add(card,"small",msg.stamp+" · Excerpt "+msg.id);
      add(card,"p",msg.body);
      add(card,"small",msg.path ? "Linked by "+msg.path.via+" from excerpt "+msg.path.from_message : msg.matched_by.join(" + "));
    });
  });
};
