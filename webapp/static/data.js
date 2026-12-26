// Data in: a file uploads as soon as it is chosen or dropped, with a clear "working" state.
(() => {
  const size = (n) => (n < 1048576 ? Math.round(n / 1024) + " KB" : (n / 1048576).toFixed(1) + " MB");

  document.querySelectorAll("form.zone").forEach((form) => {
    const input = form.querySelector("input[type=file]");
    const busy = form.querySelector(".zone-busy");
    const send = () => {
      if (!input.files.length) return;
      const names = [...input.files].map((f) => `${f.name} (${size(f.size)})`).join(", ");
      if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) { input.value = ""; return; }
      form.classList.add("is-busy");
      busy.hidden = false;
      busy.textContent = `Uploading ${names}. Reading it can take a few seconds, please wait…`;
      form.submit();
    };
    input.addEventListener("change", send);
    ["dragenter", "dragover"].forEach((e) => form.addEventListener(e, (ev) => { ev.preventDefault(); form.classList.add("is-over"); }));
    ["dragleave", "drop"].forEach((e) => form.addEventListener(e, (ev) => { ev.preventDefault(); form.classList.remove("is-over"); }));
    form.addEventListener("drop", (ev) => { input.files = ev.dataTransfer.files; send(); });
  });

  document.querySelectorAll("form[data-confirm]:not(.zone)").forEach((form) => {
    form.addEventListener("submit", (ev) => { if (!window.confirm(form.dataset.confirm)) ev.preventDefault(); });
  });
})();
