from pathlib import Path

import pytest
from custom_components.smart_device_manager.core.config_discovery import (
    async_discover_yaml_files,
    discover_yaml_files,
)


def test_discovers_nested_yaml_without_fixed_layout(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text("homeassistant: {}")
    (tmp_path / "automation" / "floor_1").mkdir(parents=True)
    (tmp_path / "automation" / "floor_1" / "lights.yml").write_text(
        "automation: []"
    )
    (tmp_path / "packages" / "new_package").mkdir(parents=True)
    (tmp_path / "packages" / "new_package" / "devices.yaml").write_text(
        "template: []"
    )

    result = discover_yaml_files(tmp_path)

    assert [item["path"] for item in result["files"]] == [
        "automation/floor_1/lights.yml",
        "configuration.yaml",
        "packages/new_package/devices.yaml",
    ]
    assert all(
        item["status"] == "discovered_unconfirmed" for item in result["files"]
    )
    assert result["scan_status"] == "complete"
    assert result["summary"] == {
        "files_discovered": 3,
        "files_skipped": 0,
        "errors": 0,
    }


def test_excludes_secrets_and_internal_storage(tmp_path: Path) -> None:
    (tmp_path / "secrets.yaml").write_text("api_key: do-not-return")
    (tmp_path / "packages").mkdir()
    (tmp_path / "packages" / "secrets.yml").write_text("token: do-not-return")
    (tmp_path / ".storage").mkdir()
    (tmp_path / ".storage" / "not_config.yaml").write_text("secret: value")
    (tmp_path / "packages" / "automations.yaml").write_text("automation: []")

    result = discover_yaml_files(tmp_path)

    assert [item["path"] for item in result["files"]] == [
        "packages/automations.yaml"
    ]
    skipped = {item["path"]: item["reason"] for item in result["skipped"]}
    assert skipped["secrets.yaml"] == "sensitive_file_excluded"
    assert skipped["packages/secrets.yml"] == "sensitive_file_excluded"
    assert skipped[".storage"] == "internal_directory_excluded"
    assert "do-not-return" not in str(result)


def test_hidden_yaml_paths_are_reported_as_skipped(tmp_path: Path) -> None:
    hidden_dir = tmp_path / ".hidden"
    hidden_dir.mkdir()
    (hidden_dir / "automations.yaml").write_text("automation: []")
    (tmp_path / ".old_config.yaml").write_text("automation: []")

    result = discover_yaml_files(tmp_path)

    assert result["files"] == []
    skipped = {item["path"]: item["reason"] for item in result["skipped"]}
    assert skipped[".hidden"] == "hidden_directory_excluded"
    assert skipped[".old_config.yaml"] == "hidden_file_excluded"


def test_applies_file_size_and_count_limits_and_marks_partial(
    tmp_path: Path,
) -> None:
    (tmp_path / "a.yaml").write_text("a")
    (tmp_path / "b.yaml").write_text("b" * 20)
    (tmp_path / "c.yaml").write_text("c")

    result = discover_yaml_files(tmp_path, max_files=2, max_file_size=10)

    assert [item["path"] for item in result["files"]] == ["a.yaml", "b.yaml"]
    reasons = {item["path"]: item["reason"] for item in result["skipped"]}
    assert reasons["b.yaml"] == "maximum_file_size_exceeded"
    assert reasons["."] == "maximum_file_count_reached_scan_truncated"
    assert result["scan_status"] == "partial"


def test_depth_limit_marks_scan_partial(tmp_path: Path) -> None:
    deep = tmp_path / "one" / "two"
    deep.mkdir(parents=True)
    (deep / "config.yaml").write_text("automation: []")

    result = discover_yaml_files(tmp_path, max_depth=1)

    assert result["files"] == []
    assert result["scan_status"] == "partial"
    assert result["skipped"] == [
        {"path": "one/two", "reason": "maximum_depth_exceeded"}
    ]


def test_skips_symlinks_without_following_them(tmp_path: Path) -> None:
    target = tmp_path.parent / f"{tmp_path.name}-outside.yaml"
    target.write_text("switch.secret: true")
    link = tmp_path / "linked.yaml"
    link.symlink_to(target)

    try:
        result = discover_yaml_files(tmp_path)
    finally:
        target.unlink(missing_ok=True)

    assert result["files"] == []
    assert result["skipped"] == [
        {"path": "linked.yaml", "reason": "symlink_file_excluded"}
    ]



def test_directory_count_limit_marks_scan_partial(tmp_path: Path) -> None:
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    (tmp_path / "root.yaml").write_text("root: true")
    (tmp_path / "one" / "one.yaml").write_text("one: true")
    (tmp_path / "two" / "two.yaml").write_text("two: true")

    result = discover_yaml_files(tmp_path, max_directories=2)

    assert [item["path"] for item in result["files"]] == [
        "one/one.yaml",
        "root.yaml",
    ]
    assert any(
        item["reason"] == "maximum_directory_count_reached_scan_truncated"
        for item in result["skipped"]
    )
    assert result["scan_status"] == "partial"


def test_scan_time_limit_marks_scan_partial(tmp_path: Path) -> None:
    (tmp_path / "root.yaml").write_text("root: true")

    result = discover_yaml_files(tmp_path, max_scan_seconds=0)

    assert result["files"] == []
    assert result["scan_status"] == "partial"
    assert result["skipped"] == [
        {
            "path": ".",
            "reason": "maximum_scan_time_reached_scan_truncated",
        }
    ]


async def test_async_discovery_uses_home_assistant_config_dir(hass) -> None:
    (Path(hass.config.config_dir) / "discovery_test.yaml").write_text("test: true")

    result = await async_discover_yaml_files(hass)

    assert any(item["path"] == "discovery_test.yaml" for item in result["files"])


def test_directory_entry_limit_bounds_broad_discovery(tmp_path: Path) -> None:
    (tmp_path / "one.yaml").write_text("one: true")
    (tmp_path / "two.yaml").write_text("two: true")

    result = discover_yaml_files(tmp_path, max_directory_entries=1)

    assert result["scan_status"] == "partial"
    assert len(result["files"]) <= 1
    assert any(
        item["reason"] == "maximum_directory_entry_count_reached_scan_truncated"
        for item in result["skipped"]
    )


def test_directory_open_error_keeps_other_discoveries(
    tmp_path: Path, monkeypatch
) -> None:
    import os

    child = tmp_path / "unreadable"
    child.mkdir()
    (tmp_path / "root.yaml").write_text("root: true")
    (child / "hidden.yaml").write_text("child: true")
    real_open = os.open

    def fail_child_open(path, flags, *args, **kwargs):
        if Path(path) == child:
            raise PermissionError("private directory detail")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", fail_child_open)
    result = discover_yaml_files(tmp_path)

    assert result["scan_status"] == "partial"
    assert [item["path"] for item in result["files"]] == ["root.yaml"]
    assert any(
        item["path"] == "unreadable"
        and item["reason"] == "directory_read_error"
        for item in result["errors"]
    )
    assert "private directory detail" not in str(result)


def test_directory_symlink_is_excluded_without_following_target(
    tmp_path: Path,
) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside-dir"
    outside.mkdir()
    (outside / "private.yaml").write_text("private: SDM_OUTSIDE_SENTINEL")
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError) as err:
        (outside / "private.yaml").unlink()
        outside.rmdir()
        pytest.skip(f"symlinks unavailable: {type(err).__name__}")

    try:
        result = discover_yaml_files(tmp_path)
    finally:
        linked.unlink(missing_ok=True)
        (outside / "private.yaml").unlink(missing_ok=True)
        outside.rmdir()

    assert result["files"] == []
    assert result["skipped"] == [
        {"path": "linked", "reason": "symlink_directory_excluded"}
    ]
    assert "SDM_OUTSIDE_SENTINEL" not in str(result)
    assert "private.yaml" not in str(result)


def test_directory_replaced_by_symlink_during_scan_is_discarded(
    tmp_path: Path, monkeypatch
) -> None:
    import os

    child = tmp_path / "child"
    child.mkdir()
    (child / "safe.yaml").write_text("safe: true")
    outside = tmp_path.parent / f"{tmp_path.name}-outside-race"
    outside.mkdir()
    (outside / "private.yaml").write_text("private: SDM_RACE_SENTINEL")
    original = tmp_path / "child-original"
    real_scandir = os.scandir
    swapped = False
    child_stat = child.stat()

    def replace_before_scandir(path):
        nonlocal swapped
        if isinstance(path, int):
            descriptor_stat = os.fstat(path)
            if (
                not swapped
                and (descriptor_stat.st_dev, descriptor_stat.st_ino)
                == (child_stat.st_dev, child_stat.st_ino)
            ):
                child.rename(original)
                child.symlink_to(outside, target_is_directory=True)
                swapped = True
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", replace_before_scandir)
    try:
        result = discover_yaml_files(tmp_path)
    finally:
        if child.is_symlink():
            child.unlink()
        if original.exists():
            original.rename(child)
        (outside / "private.yaml").unlink(missing_ok=True)
        outside.rmdir()

    assert swapped is True
    assert result["scan_status"] == "partial"
    assert not any(item["path"].startswith("child/") for item in result["files"])
    assert "SDM_RACE_SENTINEL" not in str(result)
    assert any(
        item["reason"] == "directory_changed_during_scan"
        for item in result["skipped"]
    )


def test_non_regular_yaml_candidate_is_reported(tmp_path: Path) -> None:
    import os

    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO files are unavailable on this platform")
    fifo = tmp_path / "special.yaml"
    try:
        os.mkfifo(fifo)
    except (OSError, NotImplementedError) as err:
        pytest.skip(f"FIFO creation unavailable: {type(err).__name__}")

    result = discover_yaml_files(tmp_path)

    assert result["files"] == []
    assert result["scan_status"] == "complete"
    assert result["skipped"] == [
        {"path": "special.yaml", "reason": "non_regular_file_excluded"}
    ]


def test_scan_time_budget_is_checked_during_directory_enumeration(
    tmp_path: Path, monkeypatch
) -> None:
    from types import SimpleNamespace

    import custom_components.smart_device_manager.core.config_discovery as module

    (tmp_path / "one.yaml").write_text("one: true")
    (tmp_path / "two.yaml").write_text("two: true")
    calls = 0

    def monotonic() -> float:
        nonlocal calls
        calls += 1
        return 0.0 if calls < 4 else 1.0

    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=monotonic))

    result = discover_yaml_files(tmp_path, max_scan_seconds=0.5)

    assert result["scan_status"] == "partial"
    assert len(result["files"]) <= 1
    assert any(
        item["reason"] == "maximum_scan_time_reached_scan_truncated"
        for item in result["skipped"]
    )
