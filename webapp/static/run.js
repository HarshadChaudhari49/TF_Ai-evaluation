// The Run page: show the cost before starting, start/stop the run, and follow its progress.
(() => {
  const form = document.getElementById("run-form");
  if (!form) return;
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const query = () => new URLSearchParams(new FormData(form)).toString();
  const rupees = (n) => "₹" + Number(n).toLocaleString("en-IN", { maximumFractionDigits: 0 });

  async function showEstimate() {
    const box = $("estimate");
    const data = new FormData(form);
    if (!data.getAll("assignment").length || !data.getAll("model").length) {
      box.innerHTML = '<p class="muted">Choose assignments and models to see the cost first.</p>';
      return;
    }
    const r = await (await fetch("/api/estimate?" + query())).json();
    if (r.models.every((m) => m.todo === 0)) {
      box.innerHTML = `<p><b>Nothing new to evaluate.</b> All ${r.rows} submissions already have saved results for the chosen models, so this run would cost nothing.</p>
        <p class="muted">To evaluate them again, tick “Evaluate again even if a result already exists”.</p>`;
      return;
    }
    let total = 0, known = true;
    const rows = r.models.map((m) => {
      if (m.inr === null) known = false; else total += m.inr;
      const cost = m.inr === null ? "No estimate yet" : rupees(m.inr);
      const time = m.minutes === null ? "" : ` · about ${m.minutes} min`;
      const warn = !m.has_key ? ' <span class="error-text">No API key</span>' : !m.priced ? ' <span class="error-text">No price set</span>' : "";
      return `<tr><td>${esc(m.short)}${warn}</td><td class="num">${m.todo} to evaluate</td><td class="num">${m.reused} reused</td><td class="num">${cost}${time}</td></tr>`;
    }).join("");
    const basis = r.models.map((m) => m.basis).find(Boolean);
    box.innerHTML = `<p><span class="big">${known ? rupees(total) : "Cost unknown"}</span> <span class="muted">estimated for ${r.rows} submissions</span></p>
      <table class="plain"><tbody>${rows}</tbody></table>
      ${basis ? `<p class="muted">Based on ${esc(basis)}. Real cost is shown while the run goes.</p>` : '<p class="muted">No earlier runs to base a cost on.</p>'}`;
  }
  form.addEventListener("change", showEstimate);
  showEstimate();

  let timer = null;
  const live = $("live");
  function render(j) {
    if (!j) return;
    live.hidden = false;
    const running = j.state === "running" || j.state === "stopping";
    const pct = j.total ? Math.round((j.done / j.total) * 100) : 0;
    $("bar-fill").style.width = pct + "%";
    live.querySelector(".bar").setAttribute("aria-valuenow", pct);
    $("live-title").textContent = { running: "Run in progress", stopping: "Stopping…", done: "Run finished", stopped: "Run stopped", error: "Run stopped by an error" }[j.state];
    $("live-line").textContent = j.message || `${j.done} of ${j.total} finished${running && j.current_model ? " · now running " + j.current_model : ""}`;
    $("t-eval").textContent = j.evaluated; $("t-cached").textContent = j.cached; $("t-skip").textContent = j.skipped; $("t-fail").textContent = j.failed;
    $("t-cost").textContent = rupees(j.cost_inr); $("t-time").textContent = j.elapsed >= 60 ? Math.floor(j.elapsed / 60) + "m " + (j.elapsed % 60) + "s" : j.elapsed + "s";
    $("stop").hidden = !running; $("stop").disabled = j.state === "stopping";
    $("start").disabled = running;
    $("problems-wrap").hidden = !j.problems.length;
    $("problems").innerHTML = j.problems.map((p) => `<li><b>${esc(p.who)}</b> · ${esc(p.model)} · ${esc(p.status)}<br><span class="muted">${esc(p.note)}</span></li>`).join("");
    $("log").innerHTML = j.log.map((l) => `<li><time>${esc(l.t)}</time>${esc(l.text)}</li>`).join("");
    if (!running && timer) { clearInterval(timer); timer = null; }
  }
  async function poll() { render(await (await fetch("/api/job")).json()); }
  function follow() { if (!timer) timer = setInterval(poll, 1500); poll(); }

  $("start").addEventListener("click", async () => {
    $("start-error").textContent = "";
    const r = await fetch("/api/run/start", { method: "POST", body: new FormData(form) });
    const j = await r.json();
    if (!r.ok) { $("start-error").textContent = j.error; return; }
    follow();
  });
  $("stop").addEventListener("click", async () => { await fetch("/api/run/stop", { method: "POST" }); poll(); });

  fetch("/api/job").then((r) => r.json()).then((j) => { if (j) { render(j); if (j.state === "running" || j.state === "stopping") follow(); } });
})();
