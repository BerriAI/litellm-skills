#!/usr/bin/env python3
"""Collect facts for an upgrade risk check and preview supported local config edits.

  upgrade_risk.py profile --days 30          what the proxy runs today and what traffic it served
  upgrade_risk.py notes --from 1.106.0 --to 1.110.0 --out ./upgrade-risk-notes
                                              release notes and DB migrations between two versions

profile reads LITELLM_BASE_URL and LITELLM_API_KEY. It only sends GET requests and never prints
credential values. notes reads the public BerriAI/litellm-docs and BerriAI/litellm repos with git.
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

from config_migration import migrate_config

DOCS_REPO = "BerriAI/litellm-docs"
CODE_REPO = "BerriAI/litellm"
MIGRATIONS_DIR = "litellm-proxy-extras/litellm_proxy_extras/migrations"
SECRET_KEY = re.compile(r"key|secret|token|password|credential|auth|dsn|connection|url|api_base|host|header|cookie|query", re.I)
SECRET_VALUE = re.compile(r"://|^(sk|pk|xox.|gh.)[-_]|\b\d{1,3}(\.\d{1,3}){3}\b|^Bearer ", re.I)
DB_OBJECTS = {
    "credentials": "/credentials",
    "agents": "/v1/agents",
    "vector_stores": "/vector_store/list",
    "search_tools": "/search_tools/list",
    "prompts": "/prompts/list",
    "policies": "/policies/list",
}
BLOCK = re.compile(r"^:::(danger|warning|caution)[^\n]*\n(.*?)^:::\s*$", re.S | re.M)
TOP_N = 25


def http_json(url, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": "litellm-upgrade-risk", **(headers or {})})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def version_key(version):
    numbers = re.findall(r"\d+", version.split("-")[0].split("rc")[0].split(".dev")[0])
    return tuple(int(n) for n in numbers[:3]) + (0,) * (3 - len(numbers[:3]))


def clean_version(version):
    return ".".join(str(n) for n in version_key(version))


def redact(value, key=""):
    if isinstance(value, dict):
        return {k: redact(v, key if SECRET_KEY.search(key) else k) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, key) for v in value]
    if isinstance(value, str) and (SECRET_KEY.search(key) or SECRET_VALUE.search(value)):
        return "os.environ/..." if value.startswith("os.environ/") else "<redacted>"
    return value


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would forward the admin key header to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Proxy:
    def __init__(self, base_url, api_key):
        self.base_url = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {api_key}"}
        self.unavailable = {}

    def get(self, path, params=None):
        url = self.base_url + path + ("?" + urllib.parse.urlencode(params) if params else "")
        request = urllib.request.Request(url, headers={"User-Agent": "litellm-upgrade-risk", **self.headers})
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            self.unavailable[path] = f"HTTP {error.code}"
        except (urllib.error.URLError, ValueError, TimeoutError) as error:
            self.unavailable[path] = str(error)[:120]
        return None


def top(breakdown):
    rows = sorted(
        (
            {
                "name": name,
                "requests": (entry.get("metrics") or {}).get("api_requests", 0),
                "failed": (entry.get("metrics") or {}).get("failed_requests", 0),
            }
            for name, entry in (breakdown or {}).items()
        ),
        key=lambda row: -row["requests"],
    )
    return rows[:TOP_N]


def merge_breakdowns(results):
    merged = {}
    for day in results:
        for dimension, entries in (day.get("breakdown") or {}).items():
            if not isinstance(entries, dict):
                continue
            for name, entry in entries.items():
                metrics = (entry or {}).get("metrics") or {}
                slot = merged.setdefault(dimension, {}).setdefault(name, {"metrics": {}})["metrics"]
                for field in ("api_requests", "failed_requests"):
                    slot[field] = slot.get(field, 0) + (metrics.get(field) or 0)
    return merged


def traffic(proxy, days):
    end = datetime.date.today()
    params = {"start_date": (end - datetime.timedelta(days=days)).isoformat(), "end_date": end.isoformat()}
    data = proxy.get("/user/daily/activity/aggregated", params)
    if data is None:
        data = proxy.get("/user/daily/activity", {**params, "page_size": 1000})
    if data is None:
        return None
    breakdown = merge_breakdowns(data.get("results") or [])
    total = (data.get("metadata") or {}).get("total_api_requests")
    dimensions = ("endpoints", "providers", "model_groups", "models", "mcp_servers", "guardrails")
    return {"window_days": days, "total_requests": total, **{d: top(breakdown.get(d)) for d in dimensions}}


def models(proxy):
    data = proxy.get("/v2/model/info", {"size": 500}) or proxy.get("/model/info")
    if data is None:
        return None
    rows = {}
    for item in data.get("data") or []:
        params = item.get("litellm_params") or {}
        info = item.get("model_info") or {}
        extra = sorted(k for k in params if not SECRET_KEY.search(k) and k not in ("model", "custom_llm_provider"))
        row = (item.get("model_name"), params.get("model"), info.get("mode"), tuple(extra))
        rows[row] = rows.get(row, 0) + 1
    return [
        {"model_name": name, "litellm_model": model, "mode": mode, "other_params": list(extra), "deployments": count}
        for (name, model, mode, extra), count in sorted(rows.items(), key=lambda kv: str(kv[0]))
    ]


def callbacks(proxy):
    data = proxy.get("/get/config/callbacks")
    if data is None:
        return None
    return {
        "callbacks": sorted({c.get("name") for c in data.get("callbacks") or [] if c.get("name")}),
        "alerts": sorted({a.get("name") for a in data.get("alerts") or [] if isinstance(a, dict) and a.get("name")}),
    }


def names(data, keys):
    items = data if isinstance(data, list) else next((data[k] for k in keys if isinstance(data.get(k), list)), [])
    labels = ("guardrail_name", "server_name", "credential_name", "agent_name", "vector_store_name", "search_tool_name", "policy_name", "prompt_id", "alias", "name")
    return sorted({str(next((i[k] for k in labels if i.get(k)), "?")) for i in items if isinstance(i, dict)})


def set_values(data):
    """Keep the values the admin set, drop the UI field catalog."""
    values = dict(data.get("current_values") or {})
    for field in data.get("fields") or []:
        if field.get("field_value") not in (None, "", [], {}):
            values.setdefault(field.get("field_name"), field["field_value"])
    return redact(values)


def general_settings(proxy):
    """general_settings the proxy resolved from config.yaml and the database, with where each value came from."""
    fields = proxy.get("/config/list", {"config_type": "general_settings"})
    if not isinstance(fields, list):
        return None
    result = {}
    for field in fields:
        name, source = field.get("field_name"), field.get("source") or ("db" if field.get("stored_in_db") else None)
        if not source or source == "unset" or name == "pass_through_endpoints":
            continue
        result[name] = {"value": redact(field.get("field_value"), name), "source": "config.yaml" if source == "config" else source}
    return result


def pass_through(proxy):
    data = proxy.get("/config/pass_through_endpoint")
    if data is None:
        return None
    return [
        {"path": e.get("path"), "source": "config.yaml" if e.get("is_from_config") else "db"}
        for e in data.get("endpoints") or []
    ]


def read_db_config():
    """Settings saved from the Admin UI or API live in the LiteLLM_Config table, not in config.yaml."""
    url = os.environ.get("LITELLM_DATABASE_URL")
    if not url:
        return {"skipped": "LITELLM_DATABASE_URL is not set, so settings stored only in the database were not read directly"}
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    options = "-c default_transaction_read_only=on"
    if re.fullmatch(r"\w+", query.get("schema", "")):
        options += f" -c search_path={query['schema']}"
    env = {
        **os.environ,
        "PGHOST": parts.hostname or "",
        "PGPORT": str(parts.port or 5432),
        "PGUSER": urllib.parse.unquote(parts.username or ""),
        "PGPASSWORD": urllib.parse.unquote(parts.password or ""),
        "PGDATABASE": parts.path.lstrip("/"),
        "PGOPTIONS": options,
        "PGCONNECT_TIMEOUT": "15",
        **({"PGSSLMODE": query["sslmode"]} if "sslmode" in query else {}),
    }
    sql = """select coalesce(json_object_agg(param_name, param_value), '{}') from "LiteLLM_Config" """
    try:
        result = subprocess.run(("psql", "-XAtq", "-c", sql), env=env, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"error": f"could not run psql: {type(error).__name__}"}
    if result.returncode != 0:
        return {"error": "psql could not read LiteLLM_Config. Check LITELLM_DATABASE_URL and that the user can SELECT"}
    rows = json.loads(result.stdout or "{}")
    variables = rows.pop("environment_variables", None)
    sections = redact(rows)
    if isinstance(variables, dict):
        sections["environment_variables"] = sorted(variables)
    return sections


def db_config(args):
    print(json.dumps(read_db_config(), indent=2))


def profile(args):
    base_url, api_key = os.environ.get("LITELLM_BASE_URL"), os.environ.get("LITELLM_API_KEY")
    if not base_url or not api_key:
        sys.exit("Set LITELLM_BASE_URL and LITELLM_API_KEY (a proxy admin key) first")
    proxy = Proxy(base_url, api_key)
    health = proxy.get("/health/readiness/details") or proxy.get("/health/readiness") or {}
    if proxy.unavailable.get("/health/readiness/details") in ("HTTP 401", "HTTP 403"):
        sys.exit("The proxy rejected LITELLM_API_KEY. Use a proxy admin key")
    if not health:
        sys.exit(f"Could not reach the proxy at LITELLM_BASE_URL: {proxy.unavailable}")
    guardrails = proxy.get("/v2/guardrails/list") or proxy.get("/guardrails/list")
    mcp = proxy.get("/v1/mcp/server")
    settings = {
        name: set_values(data)
        for name, data in (("router", proxy.get("/router/settings")), ("cache", proxy.get("/cache/settings")))
        if data is not None
    }
    result = {
        "version": health.get("litellm_version"),
        "db": health.get("db"),
        "cache": health.get("cache"),
        "success_callbacks": health.get("success_callbacks"),
        "config_callbacks": callbacks(proxy),
        "models": models(proxy),
        "guardrails": names(guardrails, ("guardrails",)) if guardrails is not None else None,
        "mcp_servers": names(mcp, ("data", "servers")) if mcp is not None else None,
        "settings": settings,
        "general_settings": general_settings(proxy),
        "pass_through_endpoints": pass_through(proxy),
        "db_objects": {
            name: names(data, ("data", "credentials", "agents", "search_tools", "prompts", "policies"))
            for name, path in DB_OBJECTS.items()
            if (data := proxy.get(path)) is not None
        },
        "db_config": read_db_config(),
        "traffic": traffic(proxy, args.days),
        "unavailable": proxy.unavailable,
    }
    json.dump(result, sys.stdout, indent=2, default=str)
    print()


def git(*args, cwd=None):
    result = subprocess.run(("git", *args), cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"git {' '.join(args[:2])} failed: {result.stderr.strip()[:300]}")
    return result.stdout


def sparse_checkout(repo, ref, subdir, target):
    if not os.path.isdir(os.path.join(target, ".git")):
        git("clone", "--quiet", "--depth", "1", "--filter=blob:none", "--sparse", "--branch", ref, f"https://github.com/{repo}.git", target)
        git("sparse-checkout", "set", subdir, cwd=target)
    return os.path.join(target, subdir)


def tag_for(version):
    listing = git("ls-remote", "--tags", "--refs", f"https://github.com/{CODE_REPO}.git", f"v{version}*")
    refs = [line.split("refs/tags/")[1] for line in listing.splitlines() if "refs/tags/" in line]
    for candidate in (f"v{version}", f"v{version}-stable", f"v{version}-nightly"):
        if candidate in refs:
            return candidate
    exact = sorted(r for r in refs if clean_version(r) == version)
    return exact[0] if exact else None


def migrations_at(tag, out):
    path = sparse_checkout(CODE_REPO, tag, MIGRATIONS_DIR, os.path.join(out, f".litellm-{tag}"))
    if not os.path.isdir(path):
        return {}
    return {n: os.path.join(path, n, "migration.sql") for n in os.listdir(path) if os.path.isdir(os.path.join(path, n))}


def notes(args):
    start, end = version_key(args.from_version), version_key(args.to_version)
    if start >= end:
        sys.exit("--to must be newer than --from. A downgrade is not covered by release notes, see SKILL.md")
    os.makedirs(args.out, exist_ok=True)
    notes_dir = sparse_checkout(DOCS_REPO, "main", "release_notes", os.path.join(args.out, ".litellm-docs"))
    folders = sorted((f for f in os.listdir(notes_dir) if re.match(r"v\d", f)), key=version_key)
    in_range = [f for f in folders if start < version_key(f) <= end and os.path.isfile(os.path.join(notes_dir, f, "index.md"))]
    releases = []
    for folder in in_range:
        path = os.path.join(notes_dir, folder, "index.md")
        with open(path) as handle:
            blocks = [{"kind": kind, "text": body.strip()} for kind, body in BLOCK.findall(handle.read())]
        releases.append({"release": folder, "file": path, "flagged_blocks": blocks})

    from_tag, to_tag = tag_for(clean_version(args.from_version)), tag_for(clean_version(args.to_version))
    new_migrations = []
    if from_tag and to_tag:
        before, after = migrations_at(from_tag, args.out), migrations_at(to_tag, args.out)
        new_migrations = [{"name": name, "file": after[name]} for name in sorted(set(after) - set(before))]
    result = {
        "from": args.from_version,
        "to": args.to_version,
        "from_tag": from_tag,
        "to_tag": to_tag,
        "releases_with_notes": releases,
        "new_migrations": new_migrations,
        "compare_url": f"https://github.com/{CODE_REPO}/compare/{from_tag}...{to_tag}" if from_tag and to_tag else None,
        "warnings": [f"no git tag found for {v}" for v, t in ((args.from_version, from_tag), (args.to_version, to_tag)) if not t]
        + ([] if in_range else ["no release notes in this range, read the compare_url commits instead"]),
    }
    json.dump(result, sys.stdout, indent=2)
    print()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    profile_parser = commands.add_parser("profile")
    profile_parser.add_argument("--days", type=int, default=30)
    profile_parser.set_defaults(run=profile)
    commands.add_parser("db-config", help="read settings stored in Postgres").set_defaults(run=db_config)
    notes_parser = commands.add_parser("notes")
    notes_parser.add_argument("--from", dest="from_version", required=True)
    notes_parser.add_argument("--to", dest="to_version", required=True)
    notes_parser.add_argument("--out", default="./upgrade-risk-notes")
    notes_parser.set_defaults(run=notes)
    migration_parser = commands.add_parser("migrate-config", help="preview or write a local config copy")
    migration_parser.add_argument("--config", required=True, help="local source config.yaml")
    migration_parser.add_argument("--out", required=True, help="path for a new config copy")
    migration_parser.add_argument("--from", dest="from_version", required=True)
    migration_parser.add_argument("--to", dest="to_version", required=True)
    migration_parser.add_argument("--approve", help="approval digest from a reviewed preview")
    migration_parser.set_defaults(run=migrate_config)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
