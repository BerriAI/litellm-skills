"""Preview and write a local config copy for a supported stable-release migration."""

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

RETIRED_SETTING = "autorouter_savings_baseline_model"
SOURCE = "https://docs.litellm.ai/release_notes/v1.100.0/v1-100-0"


class ManualMigration(Exception):
    pass


def stable_version(text):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:-stable)?", text)
    if not match:
        raise ManualMigration("Automatic edits require exact stable versions such as v1.100.0")
    return tuple(map(int, match.groups()))


def mapping_pairs(node, yaml):
    if not isinstance(node, yaml.MappingNode) or node.tag != "tag:yaml.org,2002:map":
        raise ManualMigration("Expected a plain YAML mapping")
    keys = [key.value for key, _ in node.value if key.tag == "tag:yaml.org,2002:str"]
    if len(keys) != len(node.value) or len(set(keys)) != len(keys):
        raise ManualMigration("The config uses duplicate, merged, or non-string keys")
    return {key.value: (key, value) for key, value in node.value}


def remove_retired_setting(text, yaml):
    root = mapping_pairs(yaml.compose(text, Loader=yaml.SafeLoader), yaml)
    if "litellm_settings" not in root or root["litellm_settings"][1].tag == "tag:yaml.org,2002:null":
        return None
    settings = root["litellm_settings"][1]
    entries = mapping_pairs(settings, yaml)
    if RETIRED_SETTING not in entries:
        return None

    key, value = entries[RETIRED_SETTING]
    if (
        settings.flow_style
        or not isinstance(value, yaml.ScalarNode)
        or key.start_mark.line != value.end_mark.line
        or value.start_mark.index == value.end_mark.index
        or any(isinstance(token, (yaml.AnchorToken, yaml.AliasToken)) for token in yaml.scan(text))
    ):
        raise ManualMigration("Remove the retired setting manually for this YAML layout")

    start, end = key.start_mark.index, value.end_mark.index
    if len(entries) == 1:
        edited = text[:start] + "{}" + text[end:]
    else:
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", end)
        if line_end == -1:
            line_end = len(text)
        if text[end:line_end].strip():
            edited = text[:start] + text[end:].lstrip(" \t")
        else:
            edited = text[:line_start] + text[line_end + 1:]

    expected = yaml.safe_load(text)
    del expected["litellm_settings"][RETIRED_SETTING]
    if yaml.safe_load(edited) != expected:
        raise ManualMigration("Could not verify that the edit preserves all other settings")
    return edited


def write_config_copy(path, data):
    # Publish a complete mode-0600 file without replacing an existing destination.
    with tempfile.NamedTemporaryFile(dir=path.parent) as pending:
        pending.write(data)
        pending.flush()
        os.link(pending.name, path)


def migrate_config(args):
    try:
        current, target = stable_version(args.from_version), stable_version(args.to_version)
        if current >= target:
            raise ManualMigration("Choose a target newer than the current version")
        if not current < (1, 100, 0) <= target:
            if args.approve is not None:
                raise SystemExit("No edit to approve for this version range")
            print(json.dumps({"status": "no_supported_edit"}))
            return
        try:
            import yaml
        except ImportError:
            raise ManualMigration("Install PyYAML for automatic YAML edits or use the manual instructions") from None
        source = Path(args.config).resolve()
        output = Path(args.out).absolute()
        output = output.parent.resolve() / output.name
        if output.exists() or output.is_symlink():
            raise SystemExit("Choose a new output file. The original and existing files are never overwritten")

        try:
            original = source.read_bytes()
            replacement = remove_retired_setting(original.decode("utf-8"), yaml)
        except (UnicodeError, yaml.YAMLError, RecursionError):
            raise ManualMigration("Could not safely parse this config as UTF-8 YAML") from None
        if replacement is None:
            if args.approve is not None:
                raise SystemExit("No edit to approve. The setting is absent or the config has changed")
            print(json.dumps({"status": "no_supported_edit"}))
            return

        edit = {
            "input": str(source),
            "output": str(output),
            "from": args.from_version,
            "to": args.to_version,
            "change": f"Remove litellm_settings.{RETIRED_SETTING}, ignored on the target version",
            "required": False,
            "source": SOURCE,
        }
        data = replacement.encode("utf-8")
        digest = hashlib.sha256()
        digest.update(json.dumps(edit, sort_keys=True).encode("utf-8"))
        digest.update(hashlib.sha256(original).digest())
        digest.update(hashlib.sha256(data).digest())
        approval = digest.hexdigest()
        if args.approve is not None:
            if args.approve != approval:
                raise SystemExit("The preview changed. Review a new preview before applying")
            write_config_copy(output, data)

        print(json.dumps({
            "status": "written" if args.approve else "preview",
            **edit,
            "approval_digest": approval,
        }, indent=2))
    except ManualMigration as error:
        if args.approve is not None:
            raise SystemExit(str(error)) from None
        print(json.dumps({"status": "manual", "reason": str(error), "source": SOURCE}))
    except OSError as error:
        raise SystemExit(f"Could not read the config or write the output copy ({type(error).__name__})") from None
