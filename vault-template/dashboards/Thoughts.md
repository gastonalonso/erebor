## Thoughts

Ideas are typed in [[inbox]] as `- idea: ...`. An idea is not an action item.
Dismiss archives a thought. Make action adds one line to [[inbox]],
`- [ ] Gaston — ` plus the idea, and marks the thought acted. To undo, edit
`status` in the note.
Needs "Enable JavaScript queries" in the Dataview settings.

```dataviewjs
const thoughts = dv.pages('"thoughts"');

function statusButton(label, page, status) {
  const button = createEl("button", { text: label });
  button.onclick = () =>
    app.fileManager.processFrontMatter(
      app.vault.getAbstractFileByPath(page.file.path),
      frontmatter => { frontmatter.status = status; }
    );
  return button;
}

function makeAction(page) {
  const button = createEl("button", { text: "Make action" });
  const description = page.description ?? "";
  const action = `Gaston — ${description}`;
  button.onclick = async () => {
    const inbox = app.vault.getAbstractFileByPath("inbox.md");
    const text = await app.vault.read(inbox);
    const gap = text.endsWith("\n") || text.length === 0 ? "" : "\n";
    const line = `- [ ] ${action} ([[${page.file.name}]])\n`;
    await app.vault.append(inbox, gap + line);
    await app.fileManager.processFrontMatter(
      app.vault.getAbstractFileByPath(page.file.path),
      frontmatter => {
        frontmatter.status = "acted";
        frontmatter.action = action;
      }
    );
  };
  return button;
}

function openActions(page) {
  const box = createEl("span");
  box.appendChild(statusButton("Dismiss", page, "archived"));
  box.appendChild(document.createTextNode(" "));
  box.appendChild(makeAction(page));
  return box;
}

function updated(page) {
  const value = page.last_updated;
  if (value && typeof value.toFormat === "function") return value.toFormat("yyyy-MM-dd");
  return value ?? "";
}

function sizeColumns(widths) {
  const table = dv.container.querySelector("table:last-of-type");
  table.style.tableLayout = "fixed";
  table.style.width = "100%";
  const heads = (table.tHead?.rows[0] ?? table.rows[0])?.cells ?? [];
  widths.forEach((width, index) => {
    if (heads[index]) heads[index].style.width = width;
  });
  for (const row of table.tBodies[0]?.rows ?? []) {
    if (row.cells[0]) row.cells[0].style.overflowWrap = "anywhere";
    if (row.cells[1]) row.cells[1].style.whiteSpace = "normal";
  }
}

dv.header(3, "Open");
dv.table(
  ["Thought", "Idea", "Updated", ""],
  thoughts
    .where(p => (p.status ?? "open") === "open")
    .sort(p => p.last_updated, "desc")
    .map(p => [p.file.link, p.description ?? "", updated(p), openActions(p)])
);
sizeColumns(["14%", "58%", "12%", "16%"]);

dv.header(3, "Acted");
dv.table(
  ["Thought", "Idea", "Action"],
  thoughts
    .where(p => p.status === "acted")
    .sort(p => p.last_updated, "desc")
    .map(p => [p.file.link, p.description ?? "", p.action ?? ""])
);
sizeColumns(["14%", "56%", "30%"]);

dv.header(3, "Archived");
dv.table(
  ["Thought", "Idea", "Updated"],
  thoughts
    .where(p => p.status === "archived")
    .sort(p => p.last_updated, "desc")
    .map(p => [p.file.link, p.description ?? "", updated(p)])
);
sizeColumns(["14%", "74%", "12%"]);
```
