"""What a /deps night has done about each Dependabot pull request, by the notes in its `state.json`."""

import re

import deps_run
from viewer.shared import cut

# The repairs of a night that an executor is at or is about to be.
AT_WORK = (*deps_run.ACTIVE, "filed")
# How a night says that a held bump waits for the owner's answer: the night that prepared it, and each later one, which has no
# record of it. And how it says that a red head has nothing to run again, though it counts the head as rerun.
ASKED = re.compile(r"#(\d+) (?:asks the owner|holds its preparation and its question to the owner)")
NOT_RERUN = "no run of this head can be rerun"


def stands(last, listed, rerun, record):
    """The state the page words a pull request by: `last` is its newest event, `listed` whether GitHub still had it open,
    `rerun` the heads whose failed checks did run again, and `record` the repair that is for it. The sorting is the
    night's own report's, but that a repaired one still open waits for its rebase."""
    section, repair = deps_run.section_of([last] if last else []), record.get("state")
    if section in ("Merged", "Handed over"):
        return {"Merged": "merged", "Handed over": "handed"}[section]
    if not listed:
        return "repaired" if section == "Repaired" else "closed"
    if repair in AT_WORK:
        return "prepare" if record.get("held") else "repair"
    if not last:
        return "new"
    action, state = last.get("action"), last.get("state")
    if section == "Needs a human" or ASKED.search(last["outcome"]):
        return "person"
    if section == "Repaired" or state == "stale":
        return "rebase"
    if repair == "given" and action == deps_run.LEAVE:
        return "given"
    if state == "young":
        return "young"
    if last.get("oid") in rerun and (action == "rerun" or state == "pending"):
        return "rerun"
    # A red head waits for `main`'s checks and not for its own.
    return "checks" if state == "pending" and not last["outcome"].startswith("red") else "waits"


def bumps(notes, slug):
    """Each pull request a night's `notes` tell of, by its number: its title without the commit's prefix, its state by
    `stands`, why in the night's own words, and the issue of the repair it is in. `slug` is the repository on GitHub, None
    where it is not known, and then nothing has an address."""
    events = [event for event in notes.get("events") or [] if event.get("pr") is not None]
    last = {event["pr"]: event for event in events}
    rerun = {*(notes.get("rerun") or [])} - {event["oid"] for event in events if event["outcome"].startswith(NOT_RERUN)}
    titles = {
        **{number: event["title"] for number, event in last.items()},
        **{int(number): title for number, title in (notes.get("seen") or {}).items()}}
    repairs = {pr: record for record in (notes.get("repairs") or {}).values() for pr in record.get("prs") or []}
    # None until the night's first list, when nothing is known to be closed.
    listed, home, found = notes.get("listed"), f"https://github.com/{slug}", []
    for number, title in sorted(titles.items()):
        event, record = last.get(number), repairs.get(number, {})
        state = stands(event, listed is None or number in listed, rerun, record)
        asked = ASKED.search(event["outcome"]) if event else None
        issue = int(asked[1]) if asked else record.get("issue") if state in ("repair", "prepare", "given", "person") else None
        found.append({
            "number": number,
            "title": cut(deps_run.PREFIX.sub("", title)),
            "url": slug and f"{home}/pull/{number}",
            "state": state,
            "why": cut(event["outcome"]) if event else "",
            "issue": issue and {"number": issue, "url": slug and f"{home}/issues/{issue}"}})
    return found
