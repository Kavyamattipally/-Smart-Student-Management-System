(() => {
  document.querySelectorAll("[data-copy-target]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sel = btn.getAttribute("data-copy-target");
      const target = sel ? document.querySelector(sel) : null;
      if (!target) return;
      const text =
        target instanceof HTMLTextAreaElement || target instanceof HTMLInputElement
          ? target.value
          : target.innerText || "";
      const doneLabel = btn.getAttribute("data-copy-done") || "Copied";
      const defaultLabel =
        btn.getAttribute("data-copy-label") || btn.textContent?.trim() || "Copy";
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = doneLabel;
        setTimeout(() => {
          btn.textContent = defaultLabel;
        }, 1600);
      } catch {
        btn.textContent = "Copy blocked";
        setTimeout(() => {
          btn.textContent = defaultLabel;
        }, 2000);
      }
    });
  });

  document.querySelectorAll("[data-download-text]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sel = btn.getAttribute("data-download-text");
      const name = btn.getAttribute("data-download-filename") || "download.txt";
      const el = sel ? document.querySelector(sel) : null;
      if (!el) return;
      const text =
        el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement
          ? el.value
          : el.innerText || "";
      const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    });
  });

  document.querySelectorAll("[data-upload-form]").forEach((form) => {
    const input = form.querySelector('input[type="file"]');
    const status = form.querySelector("#upload-status");
    const btn = form.querySelector("[data-upload-submit]");
    const drop = form.querySelector(".file-drop");
    const staged = form.querySelector("#upload-staged");
    const stagedName = form.querySelector("#upload-staged-name");
    const stagedSize = form.querySelector("#upload-staged-size");
    const stagedAvatar = form.querySelector("#upload-staged-avatar");
    const stagedClear = form.querySelector("#upload-staged-clear");
    const hint = form.querySelector("#upload-staged-hint");
    if (!input || !status || !btn) return;
    const defaultLabel = btn.textContent?.trim() || "Upload";

    const describe = () => {
      const f = input.files && input.files[0];
      if (!f) {
        status.textContent = "";
        drop?.classList.remove("file-drop--active");
        btn.textContent = defaultLabel;
        btn.disabled = false;
        if (hint) hint.hidden = false;
        staged?.setAttribute("hidden", "");
        return;
      }
      const kb = (f.size / 1024).toFixed(f.size > 102400 ? 0 : 1);
      status.textContent = `Ready — press ${defaultLabel} to add this file to your list below.`;
      drop?.classList.add("file-drop--active");
      if (hint) hint.hidden = true;
      if (staged && stagedName && stagedSize && stagedAvatar) {
        staged.removeAttribute("hidden");
        stagedName.textContent = f.name;
        stagedSize.textContent = `${kb} KB · not uploaded until you confirm`;
        stagedAvatar.textContent = (f.name.trim().charAt(0) || "?").toUpperCase();
      }
    };

    input.addEventListener("change", describe);
    stagedClear?.addEventListener("click", () => {
      input.value = "";
      describe();
    });
    ["dragenter", "dragover"].forEach((ev) => {
      drop?.addEventListener(ev, (e) => {
        e.preventDefault();
        drop.classList.add("file-drop--drag");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      drop?.addEventListener(ev, (e) => {
        e.preventDefault();
        drop.classList.remove("file-drop--drag");
      });
    });
    drop?.addEventListener("drop", (e) => {
      const dt = e.dataTransfer;
      if (!dt?.files?.length) return;
      try {
        const list = new DataTransfer();
        list.items.add(dt.files[0]);
        input.files = list.files;
      } catch {
        /* some browsers block programmatic assignment */
      }
      describe();
    });

    form.addEventListener("submit", () => {
      if (!input.files?.length) return;
      btn.disabled = true;
      btn.textContent = "Uploading…";
    });
  });

  document.querySelectorAll("form[data-checklist-profile-map]").forEach((form) => {
    let map = {};
    try {
      map = JSON.parse(form.getAttribute("data-checklist-profile-map") || "{}");
    } catch {
      return;
    }
    const sel = form.querySelector('select[name="student_id"]');
    const hint = form.querySelector("[data-checklist-dynamic-hint]");
    if (!sel || !hint) return;
    const render = () => {
      const id = sel.value;
      if (!id) {
        hint.textContent = "";
        return;
      }
      const done = Boolean(map[id]);
      hint.textContent = done
        ? "For this profile, this checklist item is already done. Submit toggles it back to not done."
        : "For this profile, this item is not done yet. Submit marks it complete.";
    };
    sel.addEventListener("change", render);
    render();
  });
})();
