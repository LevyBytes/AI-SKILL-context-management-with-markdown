# Skill links

Open when linking skills from one central folder into the user's or a project's skills folders with `scripts/install/link_skills.py`, declaring a project's links in its setup manifest, or finding out why a linked skill does not load.

## Where each harness reads skills

- Claude Code reads the user's `~/.claude/skills` and each project's `.claude/skills`.
- Codex reads the user's `~/.agents/skills` and each project's `.agents/skills`.

A skill is a folder directly in one of these folders, holding `SKILL.md`. Anywhere else it loads in neither harness: a project's `.codex/skills`, for example, is read by nothing, so setup and the validator refuse a link there.

## One central folder

Keep each skill once, in a central folder such as the one `DEVSKILLS` names, and link it into the folders the harnesses read. Every project then uses the same files, an improvement reaches all of them at once, and no copy takes storage. A harness reads a linked skill folder the same way it reads a copied one.

- A link in the user's folders makes the skill available in every project that harness opens.
- A link in a project's folders makes it available in that project only. Use it for a skill that should not load everywhere.

## Linking with the script

[`scripts/install/link_skills.py`](../scripts/install/link_skills.py) needs Python 3.12 or newer and only the standard library. Each skill is a direct subfolder of the central folder holding `SKILL.md`; other folders are skipped.

```text
python scripts/install/link_skills.py --skill <name> --apply
python scripts/install/link_skills.py --project-root <project folder> --skill <name> --apply
python scripts/install/link_skills.py --project-root <project folder> --harness codex --exclude <name>
python scripts/install/link_skills.py --skills-root <central folder> --into <skills folder> --apply
python scripts/install/link_skills.py --self-test --work <fixture folder>
```

- Without `--skills-root` it takes the central folder from `DEVSKILLS`, and refuses when that is not set. Without `--skill` it links every skill there; `--exclude` leaves one out and can be repeated.
- Without `--into` it links into both harness folders: in the `--project-root` folder when one is given, otherwise in the user's home folder. `--harness claude` or `--harness codex` limits that to one harness. `--into` names any other skills folder and cannot be combined with `--harness`.
- Without `--apply` it prints the plan: each link it would make, each link already correct and each conflict. With `--apply` it makes the planned links and any missing skills folder.
- On Windows each link is a directory junction, made with CPython's own junction call rather than `cmd /c mklink`, which reads `&`, `^` and `%` in a path as its own syntax; it needs no administrator rights. Elsewhere it is a symbolic link. After making a link it confirms that the link resolves to the central copy.
- It never deletes, moves or replaces anything. A name that is already a folder, a file or a link to another folder is a conflict, and when any conflict exists it makes no link at all, so a run never leaves a partial set. A second run changes nothing and reports the links as kept.
- With `--project-root` it prints each link's search exclusion, such as `.claude/skills/<name>`. VS Code search follows a junction into the central folder, so without the exclusion every search in the project also returns the linked skills' files. Add each one to the workspace's `search.exclude` as `true`, or declare the links in the setup manifest, which adds them.
- Exit status 0 means nothing conflicted, 1 a conflict and 2 refused input.

## Declaring links in the setup manifest

A project with a [setup manifest](validation.md) declares its links there, so setup makes them and the validator checks them. Two keys declare links, and a project may use either or both:

- `skill_links` lists single links, each with `link`, the path inside the project, and `target`, the absolute folder that holds `SKILL.md`.
- `skill_sources` lists central folders, each with `root` and optional `harnesses`, `include` and `exclude`. Setup links every skill folder in `root` that holds `SKILL.md`, or only the ones `include` names, without the ones `exclude` names, into the skills folder of each harness in `harnesses`, or of both when it is left out.

```json
"skill_links": [
  {"link": ".claude/skills/house-style", "target": "D:\\dev\\team-skills\\house-style"}
],
"skill_sources": [
  {"root": "$DEVSKILLS", "harnesses": ["claude", "codex"], "exclude": ["skill-drafting"]}
]
```

- `root` is an absolute folder, or `$NAME` or `$NAME/<rest>` with an environment variable set to an absolute folder, so the manifest does not fix one machine's drive.
- An `include` name with no skill folder in `root` is refused. An `exclude` name that is not there is ignored, so removing a skill from the central folder does not break the manifest.
- A link that both keys declare must give the same target, or the manifest is refused.
- The validator expands `skill_sources` again on each run. A skill added to the central folder later shows as a missing link until setup runs again and links it.

## What setup and the validator do

Setup makes each declared link the way the script does, keeps a link that already resolves to its target, and treats anything else at that name as a conflict, so nothing is written. In full mode it also adds every link to the workspace's `search.exclude`, beside `workspace.required_search_exclusions`. With no links declared, the plan notes that skills load only from the user's folders.

The validator checks that each link sits directly in `.claude/skills` or `.agents/skills` inside the context root, resolves to its target, and that the target holds `SKILL.md`. In full mode it also checks that the workspace excludes each link from search. Master setup in `codex-cli` mode creates project skill links only under `.agents/skills`. It creates no VS Code workspace.

Setup never removes a link. To drop one, take it out of the manifest, or add its name to `exclude`, then remove the link by hand; a link is not [recycled](recycling.md), because moving it would not keep what it points to.
