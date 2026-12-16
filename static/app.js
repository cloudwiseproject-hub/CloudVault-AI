const $ = (s) => document.querySelector(s),
  el = (tag, t) =>
    Object.assign(document.createElement(tag), { textContent: t });
const button = (t, fn) => Object.assign(el("button", t), { onclick: fn });
let register = true,
  account = "",
  view = "All files",
  gen = 0,
  busy = false;
async function api(path, data) {
  const r = await fetch(
    "/api/" + path,
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "X-Vault": "1",
            "Content-Type":
              data instanceof Blob
                ? "application/octet-stream"
                : "application/json",
          },
          body: data instanceof Blob ? data : JSON.stringify(data),
        },
  );
  if (!r.ok && path === "ask" && r.status === 429)
    throw Error("Both chat workers are busy. Please try again shortly.");
  if (!r.ok)
    throw Error(
      {
        401: "Sign in again or check your password.",
        409: "Account or upload already exists.",
        429: "Too many attempts. Wait one minute.",
        400: "Check the name and password length.",
      }[r.status] || "Request failed (" + r.status + ")",
    );
  return r.json();
}
window.onunhandledrejection = (e) =>
  ($("#status").textContent = e.reason.message);
$("#switch").onclick = () => {
  register = !register;
  $("#heading").textContent = register ? "Create your vault" : "Welcome back";
  $("#submit").textContent = register ? "Create account →" : "Sign in →";
  $("#switch").textContent = register
    ? "Already registered? Sign in"
    : "Create a new account";
  $("#error").textContent = "";
};
$("#login").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const credentials = {
      user: $("#user").value,
      password: $("#pass").value,
      register,
    };
    const res = await api("auth", credentials);
    if (res.challenge) {
      const otp = prompt("Enter the current 6-digit authenticator code");
      if (!otp) return;
      await api("auth", { ...credentials, otp });
    }
    $("#pass").value = "";
    await refresh();
  } catch (err) {
    $("#error").textContent = err.message;
  }
};
$("#logout").onclick = async () => {
  await api("logout", {});
  location.reload();
};
const size = (n) =>
  n < 1024
    ? n + " B"
    : n < 1048576
      ? (n / 1024).toFixed(1) + " KB"
      : (n / 1048576).toFixed(1) + " MB";
function modal(t) {
  $("#caption").textContent = t;
  $("#details").replaceChildren();
  $("dialog").showModal();
  return $("#details");
}
$("#close").onclick = () => $("dialog").close();
const field = (type, hint) =>
  Object.assign(el("input", ""), {
    type,
    placeholder: hint,
    autocomplete: "off",
  });
function report(box, fn) {
  return async () => {
    try {
      await fn();
    } catch (err) {
      box.append(el("p", err.message));
    }
  };
}
$("#security").onclick = async () => {
  const data = await api("account"),
    box = modal("Account security");
  const pass = field("password", "Current password"),
    code = field("text", "6-digit authenticator code"),
    next = field("password", "New password · 10+ characters");
  box.append(
    el("p", "Two-step sign-in is " + (data.enabled ? "on" : "off")),
    pass,
  );
  if (data.enabled) box.append(code);
  const update = async (extra) =>
    api("account", { password: pass.value, code: code.value, ...extra });
  const done = () =>
    modal("Security settings saved").append(
      el("p", "Other sessions have been signed out."),
    );
  box.append(
    button(
      data.enabled ? "Disable two-step sign-in" : "Set up two-step sign-in",
      report(box, async () => {
        const result = await update({});
        if (data.enabled) return done();
        box.replaceChildren(
          el(
            "p",
            "Save this key somewhere private. You need it if you lose your phone. Add it manually in your authenticator app as a time-based key.",
          ),
          el("pre", result.secret),
          code,
          button(
            "Verify and enable",
            report(box, async () => {
              await update(result);
              done();
            }),
          ),
        );
      }),
    ),
    next,
    button(
      "Change password",
      report(box, async () => {
        if (!next.value) throw Error("Enter a new password");
        await update({ new: next.value });
        done();
      }),
    ),
    el("h3", "Recent activity"),
  );
  for (const [at, msg] of data.events)
    box.append(el("p", new Date(at * 1000).toLocaleString() + " · " + msg));
};
async function preview(f) {
  const data = await api("preview/" + f.id),
    box = modal(f.name);
  if (!data.text) {
    box.append(
      el(
        "p",
        f.state === "pending"
          ? "Indexing in progress. Reopen this preview shortly."
          : "No text preview. Download to view the original.",
      ),
    );
    return;
  }
  const q = field("search", "Ask a question or enter a topic"),
    answers = el("section", "");
  answers.append(
    el("h3", "Key passages"),
    ...data.lines.map((t) => el("p", t)),
  );
  const find = button(
    "Find passages",
    report(box, async () => {
      const res = await api(
        "preview/" + f.id + "?q=" + encodeURIComponent(q.value),
      );
      answers.replaceChildren(
        el("h3", res.lines.length ? "Matching passages" : "No matching text"),
        ...res.lines.map((t) => el("p", t)),
      );
    }),
  );
  q.onkeydown = (e) => {
    if (e.key === "Enter") find.click();
  };
  box.append(
    q,
    find,
    answers,
    el("h3", "Text preview · first 24,000 characters"),
    el("pre", data.text),
  );
}
let shareOrigin = "";
function sendFile(f) {
  const box = modal("Send a copy");
  const download = Object.assign(el("a", "Download attachment"), {
    href: "/api/file/" + f.id,
  });
  box.append(
    el(
      "p",
      "Attach " +
        f.name +
        " to your email or WhatsApp message. Copies cannot be revoked.",
    ),
    download,
  );
  if (!navigator.canShare || !navigator.share || f.size > 32 * 1048576) return;
  const prepare = button(
    "Prepare to share",
    report(box, async () => {
      prepare.disabled = true;
      const res = await fetch("/api/file/" + f.id);
      if (!res.ok) throw Error("Could not prepare file.");
      const data = {
        files: [
          new File([await res.blob()], f.name, {
            type:
              {
                docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                pdf: "application/pdf",
                txt: "text/plain",
                png: "image/png",
                jpg: "image/jpeg",
              }[f.name.split(".").pop().toLowerCase()] ||
              "application/octet-stream",
          }),
        ],
      };
      if (!navigator.canShare(data)) {
        prepare.remove();
        box.append(
          el(
            "p",
            "Your browser cannot send this file directly. Use Download attachment.",
          ),
        );
        return;
      }
      prepare.replaceWith(
        button(
          "Choose app",
          report(box, async () => {
            await navigator.share(data);
            $("dialog").close();
          }),
        ),
      );
    }),
  );
  box.append(
    el("p", "Or use your device’s sharing menu for supported formats."),
    prepare,
  );
}
function share(f) {
  const box = modal("Share this version"),
    ttl = el("select", ""),
    pass = field("password", "Optional link password · 8+ characters");
  for (const [k, v] of [
    [900, "15 minutes"],
    [3600, "1 hour"],
    [86400, "1 day"],
    [604800, "7 days"],
  ])
    ttl.append(new Option(v, k));
  ttl.value = 3600;
  box.append(
    button("Send file", () => sendFile(f)),
    el("p", "Send an attachment through email or WhatsApp."),
    el("hr", ""),
    el("h3", shareOrigin ? "Internet link" : "Local link · this computer only"),
    el(
      "p",
      shareOrigin
        ? "Keep your server and HTTPS gateway running."
        : "A 127.0.0.1 link will not work on a friend’s phone. Use Send file above or configure an HTTPS gateway.",
    ),
    ttl,
    pass,
    button(
      shareOrigin ? "Create internet link" : "Create local link",
      report(box, async () => {
        const { url } = await api(f.id + "/share", {
          ttl: +ttl.value,
          password: pass.value,
        });
        const link = Object.assign(field("text", ""), {
          value: (shareOrigin || location.origin) + url,
          readOnly: true,
        });
        box.replaceChildren(
          el(
            "p",
            (shareOrigin ? "Internet link" : "This computer only") +
              " · Expires in " +
              ttl.selectedOptions[0].text +
              ".",
          ),
          link,
          button(
            "Copy link",
            report(box, async () => {
              link.select();
              await navigator.clipboard.writeText(link.value);
              box.append(el("p", "Copied"));
            }),
          ),
        );
        link.select();
        refresh();
      }),
    ),
  );
}
function row(f, history = false) {
  const r = el("div", ""),
    s = el("span", ""),
    ext = f.name.includes(".")
      ? f.name.split(".").pop().slice(0, 5).toUpperCase()
      : "FILE";
  r.className = "row";
  const badge = el("strong", ext);
  badge.dataset.ext = ext;
  const name = f.deleted
    ? el("span", f.name)
    : button(f.name, () => preview(f));
  name.className = "filename";
  s.append(
    name,
    el(
      "em",
      [
        f.category,
        size(f.size),
        new Date(f.created * 1000).toLocaleDateString(),
        f.shared ? "Shared" : "Private",
        f.duplicate ? "Duplicate" : "",
        f.state === "pending" ? "Indexing…" : "",
      ]
        .filter(Boolean)
        .join(" · "),
    ),
  );
  const action = async (a) => {
    await api(f.id + "/" + a, {});
    $("dialog").close();
    refresh();
  };
  r.append(badge, s);
  if (f.deleted) {
    r.append(button("Restore versions", () => action("restore")));
    return r;
  }
  const a = Object.assign(el("a", "Download"), { href: "/api/file/" + f.id });
  if (!history) {
    const star = button(f.star ? "★" : "☆", () => action("star"));
    star.title = "Toggle favorite";
    star.className = "star";
    r.append(star);
  }
  r.append(a);
  if (!history)
    r.append(
      button(
        f.versions + (f.versions === 1 ? " version" : " versions"),
        async () => {
          const list = await api("files?history=" + encodeURIComponent(f.name));
          const box = modal("Version history");
          for (const v of list.files)
            box.append(
              el("p", new Date(v.created * 1000).toLocaleString()),
              row(v, true),
            );
        },
      ),
    );
  r.append(button("Share", () => share(f)));
  if (f.shared) r.append(button("Revoke links", () => action("revoke")));
  if (!history)
    r.append(
      button("Trash", () => {
        if (confirm("Move all versions to trash and revoke their links?"))
          action("delete");
      }),
    );
  return r;
}
let poll;
async function refresh() {
  const id = ++gen,
    q = $("#search").value,
    trash = view === "Trash";
  const { user, files, origin, admin } = await api(
    "files?trash=" + Number(trash) + "&q=" + encodeURIComponent(q),
  );
  if (id !== gen) return;
  clearTimeout(poll);
  if (!trash && files.some((f) => f.state === "pending"))
    poll = setTimeout(refresh, 1300);
  $("#ops").hidden = !admin;
  shareOrigin = origin;
  account = user;
  $("#welcome").hidden = true;
  $("main").hidden = false;
  $("#who").textContent = user;
  const list = files.filter(
    (f) =>
      ({
        "All files": true,
        Trash: true,
        Favorites: f.star,
        Recent: f.opened,
        Shared: f.shared,
        Duplicates: f.duplicate,
      })[view] ?? f.category === view,
  );
  if (view === "Recent") list.sort((a, b) => b.opened - a.opened);
  else if ($("#sort").value === "name")
    list.sort((a, b) => a.name.localeCompare(b.name));
  else if ($("#sort").value === "size") list.sort((a, b) => b.size - a.size);
  $("#title").textContent = view;
  const total = list.reduce((a, f) => a + f.size, 0),
    shared = list.filter((f) => f.shared).length;
  $("#stats").replaceChildren(
    ...[
      ["Files", list.length],
      ["Latest versions", size(total)],
      ["Shared files", shared],
      ["Text indexed", list.filter((f) => f.state === "indexed").length],
    ].map(([k, v]) => {
      const d = el("div", k);
      d.append(el("b", v));
      return d;
    }),
  );
  const chart = $("#chart");
  chart.replaceChildren();
  const groups = new Map();
  for (const f of list)
    groups.set(f.category, (groups.get(f.category) || 0) + f.size);
  for (const [k, v] of groups) {
    const bar = el("meter", "");
    bar.max = total || 1;
    bar.value = v;
    const d = el("div", k + " · " + size(v));
    d.append(bar);
    chart.append(d);
  }
  $("#rows").replaceChildren(...list.map((f) => row(f)));
  if (!list.length)
    $("#rows").append(el("p", q ? "No matches found." : "No files here yet."));
}
$("#sort").onchange = refresh;
$("#layout").onclick = () => {
  $("#layout").textContent = $("#rows").classList.toggle("grid")
    ? "List view"
    : "Grid view";
};
function theme(dark) {
  document.body.classList.toggle("dark", dark);
  $("#theme").textContent = dark ? "Light mode" : "Dark mode";
  localStorage.setItem("cvtheme", dark ? "dark" : "light");
}
theme(localStorage.getItem("cvtheme") === "dark");
$("#theme").onclick = () => theme(!document.body.classList.contains("dark"));
for (const t of [
  "All files",
  "Favorites",
  "Recent",
  "Shared",
  "Duplicates",
  "Trash",
  "Study",
  "Work",
  "Finance",
  "Images",
  "Media",
  "Code",
  "Other",
]) {
  const b = button(t, () => {
    view = t;
    $(".active").className = "";
    b.className = "active";
    refresh();
  });
  if (t === view) b.className = "active";
  $("nav").append(b);
}
let timer;
$("#search").oninput = () => {
  clearTimeout(timer);
  timer = setTimeout(refresh, 280);
};
$("#upload").onclick = $("#browse").onclick = () => $("#picker").click();
$("#picker").onchange = (e) => {
  upload([...e.target.files]);
  e.target.value = "";
};
$("#drop").ondragover = (e) => e.preventDefault();
$("#drop").ondrop = (e) => {
  e.preventDefault();
  upload([...e.dataTransfer.files]);
};
async function upload(files) {
  if (busy) return;
  busy = true;
  const msg = $("#status");
  try {
    for (const f of files) {
      if (f.size > 512 * 1048576) throw Error("File exceeds 512 MB");
      const key = JSON.stringify([account, f.name, f.size, f.lastModified]);
      const job = localStorage.getItem(key) || crypto.randomUUID();
      localStorage.setItem(key, job);
      const { parts } = await api("parts/" + job),
        hashes = [];
      for (let i = 0; i < Math.max(1, Math.ceil(f.size / 1048576)); i++) {
        msg.textContent =
          f.name +
          " · Chunk " +
          (i + 1) +
          " of " +
          Math.max(1, Math.ceil(f.size / 1048576));
        const chunk = f.slice(i * 1048576, (i + 1) * 1048576);
        const hash = Array.from(
          new Uint8Array(
            await crypto.subtle.digest("SHA-256", await chunk.arrayBuffer()),
          ),
          (n) => n.toString(16).padStart(2, "0"),
        ).join("");
        if (parts[i] && parts[i] !== hash) {
          localStorage.removeItem(key);
          throw Error("File changed.");
        }
        if (
          !parts[i] &&
          (await api("parts/" + job + "?seq=" + i, chunk)).hash !== hash
        )
          throw Error("Checksum mismatch.");
        hashes.push(hash);
        $("#progress").hidden = false;
        $("#progress").value =
          hashes.length / Math.max(1, Math.ceil(f.size / 1048576));
      }
      await api("finish/" + job, { name: f.name, hashes });
      localStorage.removeItem(key);
      $("#search").value = "";
      $("nav button").click();
    }
    msg.textContent = "Upload complete";
  } catch (e) {
    msg.textContent = e.message + " Select the file again to retry.";
  } finally {
    busy = false;
    $("#progress").hidden = true;
  }
}
refresh().catch((e) => {
  if (!e.message.startsWith("Sign in")) $("#error").textContent = e.message;
});

$("#ops").onclick = async () => {
  const metrics = await api("metrics"),
    box = modal("Server metrics");
  for (const [name, value] of Object.entries(metrics))
    box.append(el("p", name + " · " + value));
  box.append(
    el(
      "em",
      "Latest 1,000 requests in this process. Chunk storage includes trash and unfinished uploads.",
    ),
  );
};
