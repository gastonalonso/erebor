## Due

My open action items that have a `(due YYYY-MM-DD)` marker, from non-archived
topics. Undated items stay on [[In flight]]. Tick here or in the topic note.
Needs "Enable JavaScript queries" in the Dataview settings.

```dataviewjs
const DUE_RE = /\(due (\d{4}-\d{2}-\d{2})\)/;
const today = dv.luxon.DateTime.local().startOf("day");
const upcomingEnd = today.plus({ days: 14 });

const dated = [];
for (const page of dv.pages('"topics"').where(p => p.status !== "archived")) {
  for (const task of page.file.tasks) {
    if (task.completed) continue;
    if (task.section?.subpath !== "Action items") continue;
    if (!task.text.startsWith("Gaston —")) continue;
    const match = task.text.match(DUE_RE);
    if (!match) continue;
    const due = dv.luxon.DateTime.fromISO(match[1]).startOf("day");
    if (!due.isValid) continue;
    dated.push({ task, due });
  }
}
dated.sort((a, b) => a.due.toMillis() - b.due.toMillis());

function section(title, rows) {
  dv.header(3, title);
  if (rows.length === 0) {
    dv.paragraph("_None._");
    return;
  }
  dv.taskList(rows.map(row => row.task), false);
}

section("Overdue", dated.filter(row => row.due < today));
section("Today", dated.filter(row => row.due.equals(today)));
section(
  "Upcoming",
  dated.filter(row => row.due > today && row.due <= upcomingEnd)
);
section("Later", dated.filter(row => row.due > upcomingEnd));
```
