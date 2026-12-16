// Chat history lives in this tab only.
const drawer = $("#chat"),
  historyBox = $("#conversation"),
  question = $("#question"),
  scope = $("#scope");
let lastQuestion = "",
  turn = 0;
function clearThread() {
  turn++;
  lastQuestion = "";
  historyBox.replaceChildren();
  $("#suggestions").hidden = false;
  $("#send").disabled = false;
  question.value = "";
}
$("#newchat").onclick = clearThread;
$("#closechat").onclick = () => drawer.close();
scope.onchange = clearThread;
$("#ask").onclick = async () => {
  const { files } = await api("files");
  const indexed = files.filter((f) => f.state === "indexed");
  const current = scope.value;
  scope.replaceChildren(
    new Option("All indexed files (" + indexed.length + ")", ""),
    ...indexed.map((f) => new Option(f.name, f.id)),
  );
  if (indexed.some((f) => String(f.id) === current)) scope.value = current;
  else if (current) clearThread();
  $("#chatstatus").textContent = indexed.length
    ? "Local first · Gemini by request"
    : "Upload a document or wait for indexing.";
  drawer.showModal();
  question.focus();
};
for (const text of [
  "What should I study in week 3?",
  "Summarize my documents",
  "Which topics are common across files?",
]) {
  $("#suggestions").append(
    button(text, () => {
      question.value = text;
      $("#askform").requestSubmit();
    }),
  );
}
function bubble(type, t) {
  const item = el("div", t);
  item.className = type;
  historyBox.append(item);
  historyBox.scrollTop = historyBox.scrollHeight;
  return item;
}
$("#askform").onsubmit = async (e) => {
  e.preventDefault();
  const q = question.value.trim();
  if (!q || $("#send").disabled) return;
  const id = ++turn;
  $("#suggestions").hidden = true;
  $("#send").disabled = true;
  question.value = "";
  bubble("userturn", q);
  const reply = bubble("reply", "Looking for evidence…");
  try {
    const follow = q.match(
      /^(?:and |how about |what about )?(?:week |wk )?(\d+)\??$/i,
    );
    const resolved =
      follow && /week\s*\d+/i.test(lastQuestion)
        ? lastQuestion.replace(/week\s*\d+/i, "week " + follow[1])
        : q;
    const data = await api("ask", {
      question: resolved,
      id: scope.value ? Number(scope.value) : null,
      semantic: $("#semantic").checked,
      generate: $("#generate").checked,
    });
    if (turn !== id) return;
    lastQuestion = resolved;
    reply.replaceChildren(
      el(
        "small",
        "CLOUDVAULT  /  " +
          data.scope +
          " FILE" +
          (data.scope === 1 ? "" : "S"),
      ),
      el("p", data.answer),
    );
    if (data.refs.length)
      reply.append(
        button("Review for Gemini ↗", () =>
          reviewCloud(resolved, data.refs, reply),
        ),
      );
    data.refs.forEach((ref, i) => {
      const detail = el("details", "");
      const title = el(
        "summary",
        "[" + (i + 1) + "] " + ref.name + " · text line " + ref.line,
      );
      const download = Object.assign(el("a", "Download cited version"), {
        href: "/api/file/" + ref.id,
      });
      detail.append(title, el("blockquote", ref.text), download);
      reply.append(detail);
    });
    reply.append(
      el(
        "footer",
        data.mode +
          (data.limited
            ? " · Scope limited. Select a file to narrow your search."
            : ""),
      ),
    );
    reply.scrollIntoView({ block: "nearest" });
  } catch (err) {
    reply.textContent = err.message;
  } finally {
    if (id === turn) {
      $("#send").disabled = false;
      question.focus();
    }
  }
};
const review = $("#review"),
  keyField = $("#cloudKey"),
  cloudError = $("#cloudError"),
  confirmCloud = $("#confirmCloud");
$("#cancelCloud").onclick = () => review.close();
review.onclose = () => {
  keyField.value = "";
  confirmCloud.onclick = null;
  $("#sources").replaceChildren();
  $("#reviewQuestion").textContent = "";
};
function reviewCloud(q, refs, reply) {
  $("#reviewQuestion").textContent = q;
  cloudError.textContent = "";
  const checks = refs.map((ref, i) => {
    const label = el("label", ""),
      check = document.createElement("input");
    check.type = "checkbox";
    check.checked = true;
    label.append(
      check,
      el("strong", "[" + (i + 1) + "] " + ref.name + " · line " + ref.line),
      el("span", ref.text),
    );
    $("#sources").append(label);
    return check;
  });
  const count = () => {
    const n = checks.filter((c) => c.checked).length;
    confirmCloud.textContent =
      "Send " + n + " excerpt" + (n === 1 ? "" : "s") + " to Gemini";
    confirmCloud.disabled = !n;
  };
  checks.forEach((c) => (c.onchange = count));
  count();
  confirmCloud.onclick = async () => {
    if (!keyField.value.trim()) {
      cloudError.textContent =
        "Enter a Gemini key to continue or choose Cancel.";
      return;
    }
    const sources = refs
      .map(({ id, line, text }, i) => ({ id, line, text, number: i + 1 }))
      .filter((_, i) => checks[i].checked);
    const model = $("#modelID").value.trim();
    const result = el("section", "Waiting for Gemini…");
    result.className = "cloudAnswer";
    reply.querySelector(".cloudAnswer")?.remove();
    reply.insertBefore(result, reply.querySelector("details"));
    const request = api("gemini", {
      confirm: true,
      sources,
      model,
      key: keyField.value.trim(),
      question: q,
    });
    keyField.value = "";
    review.close();
    result.scrollIntoView({ block: "nearest" });
    try {
      const response = await request;
      if (response.error) {
        result.textContent = response.error;
        return;
      }
      result.replaceChildren(
        el("small", "GEMINI · CHECK THE CITATIONS"),
        el("p", response.draft),
        el(
          "footer",
          (response.model || model) +
            " · Sent sources " +
            sources.map((s) => "[" + s.number + "]").join(" "),
        ),
      );
    } catch (err) {
      result.textContent =
        "Cloud request failed. Check your login and run the local question again if files changed.";
    }
  };
  review.showModal();
  review.scrollTop = 0;
}
