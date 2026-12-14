# Machine preferences and maintenance

## Reuse decisions

The Python stage of detection reports a preferences path under `DEVTOOLS/cm-setup` when the tools root is known. The filename uses a digest of the current home path to separate accounts. This is a discovery convention and provides no access control. Use only a location the owner approves for private records. If the tools root is shared without suitable permissions, keep the decisions in the owner's private records instead.

Use the existing project and the owner's original messages to recover choices when variables are missing. Inspect the actual tools folder before accepting a suggestion. Saving a custom interpreter writes `cm-setup/tools-venv.txt`. A valid default tools venv needs no override. A stale selection needs review before repair.

After approval, record each lasting project decision with [owner decisions](owner-decisions.md), citing the original message. For lasting machine choices, an agent can write a UTF-8 JSON file at the reported preferences path with the owner's approval. Substitute the exact home path and actual source references. Use no credentials, installation permissions or temporary instructions.

```json
{
  "schema": 1,
  "account": "<current home path>",
  "choices": {
    "variable_scope": {"value": "user", "source": "<owner message reference>"},
    "portable": {"value": "prefer portable tools", "source": "<owner message reference>"}
  }
}
```

Other supported keys are `DEVROOT`, `DEVSKILLS`, `DEVTOOLS`, `tools_venv` and `programs`. Each value and source is a nonempty string. Read the original evidence before relying on a choice. Detection lists conflicts with current roots. Compare other choices against current paths and scope. The file never authorizes a change or supplies executable commands.

Reread before editing. If the reported digest changed, reconcile the newer record first. Preserve malformed records and investigate. Rerun detection to verify the saved account and choices. Keep the file local and out of version control.

## Local inventory

From the skill folder use `setup.cmd -Maintain -InspectionPython "<approved absolute path to python.exe>"` or `sh setup.sh --maintain`. Add `-Optional` or `--optional` to look for Ollama, llama.cpp, ComfyUI, OpenVMM, Deno, Java and Android commands or known application folders. Inventory requires an existing Python 3.12 or newer. Windows can list candidates with `setup.cmd -Detect` without invoking them. A discovered venv can provide the approved inspection interpreter without becoming the tools venv. It installs nothing and makes no update requests.

Review the reported paths and environment variables, pip metadata, application folder and Git helper. On Windows also inspect Python alias precedence, launcher remnants and the size of old local npm and pip caches. A missing value can mean unknown or inaccessible. The portable Git configuration only describes that file. A path alone proves neither installation health nor the active version.

Where the owner requests updates, verify installed versions and current release or advisory evidence for pip in each interpreter, Git, VS Code and the selected agents. Keep unknowns visible while offline. Report each proposed change with its target, impact and reversal. For caches, confirm the active location and list contents and size before proposing recycling. Obtain separate approval before any install, upgrade, cleanup, credential helper change, environment change or PATH edit.
