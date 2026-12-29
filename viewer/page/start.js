// The page opens where its address and its record say. It comes last, since it puts every part to work.
import { $ } from "./words.js";
import { NEW, mem } from "./record.js";
import { openAt, seek } from "./journal.js";
import { pickAt } from "./graph.js";
import { scrolledTo, holdAt } from "./renew.js";
import { PAGES, named, go, runs, turnTo } from "./frame.js";

{
  const { page, journal, task, run } = named(), log = run ?? mem.run; openAt(journal); go("replaceState");
  pickAt(task);
  for (const name of ["find", "search", "kind", "look", "lookkind", "lookdays"]) $(name).value = mem[name];
  // What the boxes hold from now on is theirs; the two whose choices the server gives take theirs with its first answer.
  mem.look = mem.lookkind = "";
  // A choice the page no longer offers leaves the box with none.
  for (const [name, first] of [["kind", ""], ["lookkind", ""], ["lookdays", NEW.lookdays]]) if ($(name).selectedIndex < 0) $(name).value = first;
  for (const name of ["all", "follow"]) $(name).checked = mem[name];
  $("archive").open = mem.archive;
  if (log) seek(log, log === mem.run ? mem : {});
  const to = page ?? (PAGES.includes(mem.page) ? mem.page : "log"), at = scrolledTo();
  turnTo(to, at?.[0]); if (at && to !== "log") holdAt(at);
}
runs();
