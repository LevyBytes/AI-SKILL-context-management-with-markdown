# Folder layout

Open when choosing where a project keeps its context, evidence, deliverables, workspace file and temp files.

## Name the folders a project needs

Start from the project's existing folders and give a folder to each role the workflow needs; the skill prescribes no fixed tree.

Typical roles are the providers' settings, the context documents, the VS Code workspace file, task evidence, deliverables for the maintainer and each provider's temp folder.

Create `.claude` and `.codex` only for the providers the project uses. `context`, `work` and `_workspace` are the names the templates use, and a project can choose others.

The manifest templates name the context folder `context`, in `context.docs_folder`. It holds the main documents, the decision record, the checkpoints and the tool map, and setup copies the skill's context scripts into `context/scripts/` and their manuals into `context/manuals/`. A `docs` folder stays free for the project's own documentation, such as a site that GitHub Pages publishes from it.

## Project folder prefix

A project folder's name can start with text the owner puts on every project, such as `Kaizen_` in `Kaizen_Planner`. Pass it to setup as `--name-prefix`, which puts it in front of the project folder's name and records it in `project.name_prefix`, as [Initialization](initialization.md#a-prefix-on-the-project-folder) describes. The templates leave it empty.

The prefix applies to the project folder, and to the name of that folder in the VS Code workspace. The window title, the launcher and the headings of the brief and the routers leave it out, so `Kaizen_Planner` shows `Planner` and opens with `open_Planner_vscode.cmd`. Master setup does this from the prefix it asks for, the [single setup tasks](setup-tasks.md) take it as `--name-prefix`, and the validator warns when a title or launcher repeats it. The main documents keep their own names: `FEATURES.md` and its `FEATURES_<topic>.md` breakouts, `<Noun1>_<Noun2>_<Noun3>_FEATURES.md` with its own breakouts for each other repository, the same pattern for blockers, gotchas, debrief entries and vulnerabilities, and `DEFINITIONS.md` and `UNIVERSAL.md` with their `DEFINITIONS_<topic>.md` and `UNIVERSAL_<topic>.md` breakouts and no project name, as [Context management](context-management.md#main-documents) describes.

## Single-root and split-root projects

In a single-root project, the context, the source and the repository's own instructions stay together unless the project chooses otherwise.

In a split-root project, the context and evidence stay in the context root, and the source repository keeps its own files under its own instructions.

Do not move maintained source, runtime data or existing documentation just to copy another project's layout.

## Where task output goes

Declare the evidence folder as `context.work_root`, `work` in the templates. Each task gets its own folder there, `<yyyyMMddHHmm>_<subject>`, for its tools, evidence, backups and the files it [recycles](recycling.md). Declare `context.session_log_copies`, `work/codex_sessions` in the templates, for the [session log copies](session-log-copies.md), and `context.tools_root`, `support_scripts` in the templates, for the project's own tools, which its [tool map](tool-map.md) lists.

Put context that both agents reuse where both can find it, and keep long command output and recovery material out of the router that every session loads.

The templates put Claude Code's temp folder in `work/temp` and Codex's in `work/tmp`, where the hooks ask for no task record. A project can choose others in the manifest, and its deliverable folder too.

Databases, schemas, migrations and their checks are outside this skill; use a workflow chosen for them when a project needs one.

Add folders for generated files, graphs, lints, runtime data, session data, project skills or a programming language only when the chosen workflow owns and uses them.

A research workflow keeps fetched papers, articles and transcripts in one store that every project shares, the folder `RESEARCH` names outside every repository, which each project's workspace lists as a folder rather than a link: studies in `$RESEARCH/studies/`, opinions in `$RESEARCH/opinions/`, loose documentation in `$RESEARCH/documentation/` and transcripts in `$RESEARCH/YouTube/`, as [Research store](research-store.md) describes. Technical documentation from outside sources that the work follows goes in `references/<language or content name>/` at the context root, organized as [Technical documentation](technical-documentation/INDEX.md) describes.

## Running setup again

Create only the declared folders that are missing, and never delete or replace an existing folder.

Compare each planned file with the bytes already there, keep content the workflow does not own, and report a conflict instead of overwriting.

Record each folder and file created or changed, so a later run can tell what was kept from what was missed.
