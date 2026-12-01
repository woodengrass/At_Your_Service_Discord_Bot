import ast
from collections.abc import Iterator
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

from core import guild_setting_definitions

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FEATURES = PROJECT_ROOT / "features"


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _imports(tree: ast.Module, path: Path) -> Iterator[tuple[str, int]]:
    package = ".".join(path.relative_to(PROJECT_ROOT).parent.parts)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            yield base, node.lineno
            for alias in node.names:
                yield f"{base}.{alias.name}", node.lineno


def _panel_paths() -> Iterator[Path]:
    yield from FEATURES.rglob("panel.py")
    yield from FEATURES.rglob("views.py")
    yield from (PROJECT_ROOT / "hubs").rglob("panel.py")


def test_panels_and_console_use_feature_apis() -> None:
    violations: set[str] = set()
    for path in (*_panel_paths(), PROJECT_ROOT / "admin" / "console.py"):
        tree = _parse(path)
        relative = path.relative_to(PROJECT_ROOT)
        for imported, line in _imports(tree, path):
            parts = imported.split(".")
            if parts[0] == "hubs" and path.is_relative_to(FEATURES):
                violations.add(f"{relative}:{line}: Pass navigation callbacks from the hub instead of importing it.")
            if parts[0] in {"features", "hubs"} and "cog" in parts:
                violations.add(f"{relative}:{line}: Import a shared view or feature service instead of the cog.")
            if parts[0] == "features" and "repository" in parts:
                violations.add(f"{relative}:{line}: Use the feature service or store API instead of its repository.")
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "get_cog":
                violations.add(f"{relative}:{node.lineno}: Use a service or callback instead of get_cog.")

    assert not violations, "\n".join(sorted(violations))


def _setting_argument(call: ast.Call, position: int, name: str) -> ast.expr | None:
    if position < len(call.args):
        return call.args[position]
    return next((keyword.value for keyword in call.keywords if keyword.arg == name), None)


def test_panel_switches_use_atomic_setting_toggles() -> None:
    boolean_settings = {
        name
        for name, setting in vars(guild_setting_definitions).items()
        if isinstance(setting, guild_setting_definitions.Setting) and isinstance(setting.default, bool)
    }
    violations: set[str] = set()
    for path in _panel_paths():
        relative = path.relative_to(PROJECT_ROOT)
        for callback in ast.walk(_parse(path)):
            if not isinstance(callback, ast.AsyncFunctionDef):
                continue
            nodes = list(ast.walk(callback))
            calls = [
                (node, func, ast.unparse(setting))
                for node in nodes
                if isinstance(node, ast.Call)
                and (func := ast.unparse(node.func)) in {"GuildSettings.get", "GuildSettings.set"}
                and (setting := _setting_argument(node, 1, "setting")) is not None
            ]
            reads = {setting for _, func, setting in calls if func == "GuildSettings.get"}
            has_negation = any(isinstance(node, ast.Not) for node in nodes)
            for node, func, setting in calls:
                if func != "GuildSettings.set":
                    continue
                if setting.rsplit(".", 1)[-1] not in boolean_settings and not (has_negation and setting in reads):
                    continue
                value = _setting_argument(node, 2, "value")
                # These are explicit commands: enabling runs lockdown before saving True.
                if (
                    relative.as_posix() == "features/verification/panel.py"
                    and setting == "VERIFICATION_ENABLED"
                    and isinstance(value, ast.Constant)
                    and isinstance(value.value, bool)
                    and (callback.name, value.value) in {
                        ("_enable_verification", True),
                        ("save_enabled", True),
                        ("toggle_enabled", False),
                    }
                ):
                    continue
                violations.add(
                    f"{relative}:{node.lineno}: Use SettingToggleButton (or GuildSettings.toggle for a custom "
                    "atomic flip) instead of reading, negating, and writing a boolean setting in a panel."
                )
    assert not violations, "\n".join(sorted(violations))


def test_feature_module_imports_are_acyclic() -> None:
    for feature in sorted(path for path in FEATURES.iterdir() if path.is_dir()):
        paths = {
            ".".join(path.relative_to(PROJECT_ROOT).with_suffix("").parts).removesuffix(".__init__"): path
            for path in sorted(feature.rglob("*.py"))
        }
        dependencies = {
            module: {name for name, _ in _imports(_parse(path), path) if name in paths and name != module}
            for module, path in paths.items()
        }
        try:
            TopologicalSorter(dependencies).prepare()
        except CycleError as error:
            cycle = " -> ".join(error.args[1])
            raise AssertionError(
                f"{cycle}: Move the shared view or logic into a module both sides can import."
            ) from None


def test_protection_features_use_the_shared_exemption_check() -> None:
    violations = []
    for feature in ("anti_spam", "honeypot", "link_checker"):
        for path in (FEATURES / feature).rglob("*.py"):
            for node in ast.walk(_parse(path)):
                references_whitelist = (
                    isinstance(node, ast.alias) and node.name == "WHITELIST"
                    or isinstance(node, ast.Attribute) and node.attr == "WHITELIST"
                    or isinstance(node, ast.Constant) and node.value == "whitelist"
                )
                if references_whitelist:
                    violations.append(
                        f"{path.relative_to(PROJECT_ROOT)}:{node.lineno}: "
                        "Use GuildSettings.is_protection_exempt(guild_id, user_id)."
                    )
    assert not violations, "\n".join(violations)


def test_attachment_consumers_use_the_bounded_downloader() -> None:
    violations = []
    for feature in ("link_checker", "voice_transcribe"):
        for path in (FEATURES / feature).rglob("*.py"):
            tree = _parse(path)
            bypasses = [line for name, line in _imports(tree, path) if name == "tempfile"]
            bypasses.extend(
                node.lineno
                for node in ast.walk(tree)
                if isinstance(node, ast.Attribute)
                and (
                    node.attr in {"iter_chunked", "iter_any", "iter_chunks"}
                    or (
                        node.attr in {"url", "proxy_url", "read", "save", "to_file"}
                        and isinstance(node.value, ast.Name)
                        and node.value.id.endswith("attachment")
                    )
                )
            )
            for line in bypasses:
                violations.append(
                    f"{path.relative_to(PROJECT_ROOT)}:{line}: "
                    "Use core.attachment_download.download_attachment and attachment_file."
                )
    assert not violations, "\n".join(violations)


def test_discord_workflows_use_shared_compensations() -> None:
    workflows = {
        "tickets": {"_create_ticket"},
        "verification": {
            "_approve_member", "_open_review_channel", "_recover_incomplete_review_creations",
            "lockdown_and_grandfather",
        },
        "custom_panels": {"PanelPublishSelect.callback"},
    }
    cleanup_calls = {
        "delete", "add_roles", "remove_roles", "remove_panel", "remove_ticket",
        "reset_review_creation", "set_permissions", "stop",
    }
    violations = []
    for feature, names in workflows.items():
        found = set()
        for path in (FEATURES / feature).rglob("*.py"):
            tree = _parse(path)
            candidates = [(node.name, node) for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)]
            candidates.extend(
                (f"{cls.name}.{node.name}", node)
                for cls in ast.walk(tree)
                if isinstance(cls, ast.ClassDef)
                for node in cls.body
                if isinstance(node, ast.AsyncFunctionDef)
            )
            for name, function in candidates:
                if name not in names:
                    continue
                found.add(name)
                calls = {
                    ast.unparse(node.func)
                    for node in ast.walk(function)
                    if isinstance(node, ast.Call)
                }
                direct_cleanup = any(
                    ast.unparse(call.func).rsplit(".", 1)[-1] in cleanup_calls
                    for handler in ast.walk(function)
                    if isinstance(handler, ast.ExceptHandler)
                    for call in ast.walk(handler)
                    if isinstance(call, ast.Call)
                )
                if (
                    direct_cleanup
                    or "Compensations" not in calls
                    or not any(call.endswith(".defer") for call in calls)
                    or not any(call.endswith(".rollback") for call in calls)
                ):
                    violations.append(f"{path.relative_to(PROJECT_ROOT)}:{function.lineno}: {name}")
        violations.extend(f"{feature}: missing workflow {name}" for name in sorted(names - found))
    message = "Register undo steps with core.compensations.Compensations and run rollback():"
    assert not violations, "\n".join([message, *violations])


def test_warning_views_use_the_wizard_session_to_manage_drafts() -> None:
    violations = []
    steps = {"WarningContentModal", "WarningTargetView", "WarningScheduleView", "WarningTimeModal"}
    for path in (FEATURES / "warnings").rglob("*.py"):
        if path.name == "wizard_state.py":
            continue
        tree = _parse(path)
        bypasses = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and node.attr in {"get", "create", "discard"}
            and ast.unparse(node.value).endswith("draft_store")
        ]
        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef) or cls.name not in steps | {"WarningWizardView"}:
                continue
            for node in ast.walk(cls):
                if not isinstance(node, ast.Call):
                    continue
                called = ast.unparse(node.func)
                if called in {"self.stop", "_get_wip_warning", "get_wip_warning"}:
                    bypasses.append(node.lineno)
                if called in steps and not any(
                    keyword.arg == "session" and ast.unparse(keyword.value) == "self.session.handoff(self)"
                    for keyword in node.keywords
                ):
                    bypasses.append(node.lineno)
        for line in bypasses:
            violations.append(
                f"{path.relative_to(PROJECT_ROOT)}:{line}: "
                "Use WarningWizardSession for draft authorization, handoff, cancel and finish."
            )
    assert not violations, "\n".join(violations)
