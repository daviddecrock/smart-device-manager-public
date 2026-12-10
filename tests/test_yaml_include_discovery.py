"""Tests for secret-safe active YAML include discovery."""

from pathlib import Path

import pytest

from custom_components.smart_device_manager.core.yaml_include_discovery import (
    discover_yaml_include_graph,
)


def test_follows_nested_includes_and_package_directory(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
        "automation: !include automations.yml\n",
        encoding="utf-8",
    )
    (tmp_path / "automations.yml").write_text("[]", encoding="utf-8")
    (tmp_path / "packages").mkdir()
    (tmp_path / "packages" / "lights.yaml").write_text(
        "script: !include scripts/lights.yaml\n", encoding="utf-8"
    )
    (tmp_path / "packages" / "scripts").mkdir()
    (tmp_path / "packages" / "scripts" / "lights.yaml").write_text(
        "sequence: []\n", encoding="utf-8"
    )

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "complete"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml",
        "automations.yml",
        "packages/lights.yaml",
        "packages/scripts/lights.yaml",
    }
    assert any(
        edge["directive"] == "!include_dir_named"
        and edge["target"] == "packages/lights.yaml"
        for edge in result["include_edges"]
    )


def test_directory_include_forms_only_select_visible_yaml_files(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "one: !include_dir_list one\n"
        "two: !include_dir_named two\n"
        "three: !include_dir_merge_list three\n"
        "four: !include_dir_merge_named four\n",
        encoding="utf-8",
    )
    for folder in ("one", "two", "three", "four"):
        directory = tmp_path / folder
        directory.mkdir()
        (directory / "included.yaml").write_text("[]", encoding="utf-8")
        (directory / "ignored.yml").write_text("[]", encoding="utf-8")
        (directory / "secrets.yaml").write_text(
            "password: do-not-read", encoding="utf-8"
        )
        (directory / ".hidden.yaml").write_text("[]", encoding="utf-8")

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "complete"
    paths = {item["path"] for item in result["reachable_files"]}
    assert paths == {
        "configuration.yaml",
        "one/included.yaml",
        "two/included.yaml",
        "three/included.yaml",
        "four/included.yaml",
    }
    assert "do-not-read" not in str(result)


def test_secret_and_environment_tags_are_never_resolved(
    tmp_path: Path, monkeypatch
) -> None:
    secret_value = "SDM_SECRET_SENTINEL_VALUE"
    env_value = "SDM_ENV_SENTINEL_VALUE"
    monkeypatch.setenv("SDM_DISCOVERY_TEST_ENV", env_value)
    (tmp_path / "secrets.yaml").write_text(
        f"test_secret: {secret_value}\n", encoding="utf-8"
    )
    (tmp_path / "configuration.yaml").write_text(
        "password: !secret test_secret\n"
        "token: !env_var SDM_DISCOVERY_TEST_ENV\n",
        encoding="utf-8",
    )

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "complete"
    assert secret_value not in str(result)
    assert env_value not in str(result)
    assert "test_secret" not in str(result)
    assert "SDM_DISCOVERY_TEST_ENV" not in str(result)
    assert "secrets.yaml" not in {item["path"] for item in result["reachable_files"]}


def test_include_cycle_is_reported_as_partial_without_recursion(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "next: !include one.yaml\n", encoding="utf-8"
    )
    (tmp_path / "one.yaml").write_text(
        "next: !include configuration.yaml\n", encoding="utf-8"
    )

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "partial"
    assert any(item["reason"] == "include_cycle" for item in result["errors"])
    assert len(result["reachable_files"]) == 2


def test_outside_include_is_blocked_and_reported_safely(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside.yaml"
    outside.write_text("private: do-not-return", encoding="utf-8")
    (tmp_path / "configuration.yaml").write_text(
        f"outside: !include ../{outside.name}\n", encoding="utf-8"
    )

    try:
        result = discover_yaml_include_graph(tmp_path)
    finally:
        outside.unlink(missing_ok=True)

    assert result["scan_status"] == "partial"
    assert any(
        item["reason"] == "include_path_outside_config"
        for item in result["errors"]
    )
    assert "do-not-return" not in str(result)
    assert outside.name not in str(result)


def test_yaml_parse_errors_do_not_return_source_text(tmp_path: Path) -> None:
    sentinel = "SDM_MALFORMED_SECRET_SENTINEL"
    (tmp_path / "configuration.yaml").write_text(
        f"broken: [\n  !secret {sentinel}\n", encoding="utf-8"
    )

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "partial"
    assert any(item["reason"] == "yaml_parse_error" for item in result["errors"])
    assert sentinel not in str(result)



def test_missing_directory_include_is_reported_as_partial(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "packages: !include_dir_named packages_missing\n",
        encoding="utf-8",
    )

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "partial"
    assert any(
        item["reason"] == "include_directory_missing"
        and item["path"] == "configuration.yaml"
        for item in result["errors"]
    )



def test_deep_yaml_recursion_is_reported_as_partial(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "configuration.yaml").write_text("ordinary: value\n", encoding="utf-8")

    def raise_recursion_error(*_args, **_kwargs):
        raise RecursionError("internal parser detail must not escape")

    monkeypatch.setattr(
        "custom_components.smart_device_manager.core.yaml_include_discovery.yaml.compose",
        raise_recursion_error,
    )

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "partial"
    assert any(
        item["reason"] == "yaml_nesting_limit_exceeded"
        and item["path"] == "configuration.yaml"
        for item in result["errors"]
    )
    assert "internal parser detail" not in str(result)



def test_directory_include_keeps_readable_files_after_subdirectory_error(
    tmp_path: Path, monkeypatch
) -> None:
    import os

    (tmp_path / "configuration.yaml").write_text(
        "packages: !include_dir_named packages\n", encoding="utf-8"
    )
    packages = tmp_path / "packages"
    unreadable = packages / "unreadable"
    unreadable.mkdir(parents=True)
    readable = packages / "readable.yaml"
    readable.write_text("value: safe\n", encoding="utf-8")
    real_scandir = os.scandir
    unreadable_stat = unreadable.stat()

    def scandir_with_subdirectory_error(path):
        if isinstance(path, int):
            descriptor_stat = os.fstat(path)
            if (descriptor_stat.st_dev, descriptor_stat.st_ino) == (
                unreadable_stat.st_dev,
                unreadable_stat.st_ino,
            ):
                raise PermissionError("private filesystem detail")
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir_with_subdirectory_error)

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml",
        "packages/readable.yaml",
    }
    assert any(
        item["reason"] == "include_directory_read_error"
        and item["path"] == "configuration.yaml"
        for item in result["errors"]
    )
    assert "private filesystem detail" not in str(result)


def test_explicit_symlink_include_is_blocked_without_reading_target(
    tmp_path: Path,
) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-linked-outside.yaml"
    outside.write_text("private: SDM_SYMLINK_TARGET_SENTINEL", encoding="utf-8")
    (tmp_path / "configuration.yaml").write_text(
        "linked: !include linked.yaml\n", encoding="utf-8"
    )
    try:
        (tmp_path / "linked.yaml").symlink_to(outside)
    except (OSError, NotImplementedError) as err:
        outside.unlink(missing_ok=True)
        pytest.skip(f"symlinks unavailable: {type(err).__name__}")

    try:
        result = discover_yaml_include_graph(tmp_path)
    finally:
        (tmp_path / "linked.yaml").unlink(missing_ok=True)
        outside.unlink(missing_ok=True)

    assert result["scan_status"] == "partial"
    assert result["reachable_files"] == [
        {"path": "configuration.yaml", "status": "reachable_from_root"}
    ]
    assert any(
        item["reason"] == "include_path_uses_symlink"
        and item["path"] == "configuration.yaml"
        for item in result["skipped"]
    )
    assert "SDM_SYMLINK_TARGET_SENTINEL" not in str(result)
    assert outside.name not in str(result)


def test_directory_include_skips_symlink_files_and_directories(
    tmp_path: Path,
) -> None:
    outside_dir = tmp_path.parent / f"{tmp_path.name}-linked-directory"
    outside_dir.mkdir()
    outside_file = tmp_path.parent / f"{tmp_path.name}-linked-file.yaml"
    outside_file.write_text(
        "private: SDM_DIRECTORY_SYMLINK_SENTINEL", encoding="utf-8"
    )
    (tmp_path / "configuration.yaml").write_text(
        "packages: !include_dir_named packages\n", encoding="utf-8"
    )
    packages = tmp_path / "packages"
    packages.mkdir()
    (packages / "regular.yaml").write_text("value: safe\n", encoding="utf-8")

    try:
        (packages / "linked.yaml").symlink_to(outside_file)
        (packages / "linked_directory").symlink_to(
            outside_dir, target_is_directory=True
        )
    except (OSError, NotImplementedError) as err:
        (packages / "linked.yaml").unlink(missing_ok=True)
        (packages / "linked_directory").unlink(missing_ok=True)
        outside_file.unlink(missing_ok=True)
        outside_dir.rmdir()
        pytest.skip(f"symlinks unavailable: {type(err).__name__}")

    try:
        result = discover_yaml_include_graph(tmp_path)
    finally:
        (packages / "linked.yaml").unlink(missing_ok=True)
        (packages / "linked_directory").unlink(missing_ok=True)
        outside_file.unlink(missing_ok=True)
        outside_dir.rmdir()

    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml",
        "packages/regular.yaml",
    }
    assert len(result["skipped"]) == 2
    assert {
        item["reason"] for item in result["skipped"]
    } == {"include_directory_contains_symlink"}
    assert "SDM_DIRECTORY_SYMLINK_SENTINEL" not in str(result)
    assert outside_file.name not in str(result)
    assert outside_dir.name not in str(result)


def test_hardlinked_include_is_skipped(tmp_path: Path) -> None:
    import os

    (tmp_path / "configuration.yaml").write_text(
        "linked: !include linked.yaml\n", encoding="utf-8"
    )
    outside = tmp_path.parent / f"{tmp_path.name}-hardlink-source.yaml"
    outside.write_text("private: SDM_HARDLINK_SENTINEL", encoding="utf-8")
    try:
        os.link(outside, tmp_path / "linked.yaml")
    except (OSError, NotImplementedError) as err:
        outside.unlink(missing_ok=True)
        pytest.skip(f"hardlinks unavailable: {type(err).__name__}")

    try:
        result = discover_yaml_include_graph(tmp_path)
    finally:
        (tmp_path / "linked.yaml").unlink(missing_ok=True)
        outside.unlink(missing_ok=True)

    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml"
    }
    assert any(
        item["reason"] == "included_file_has_multiple_links"
        for item in result["skipped"]
    )
    assert "SDM_HARDLINK_SENTINEL" not in str(result)
    assert outside.name not in str(result)


def test_include_replaced_by_symlink_before_open_is_not_read(
    tmp_path: Path, monkeypatch
) -> None:
    import os

    (tmp_path / "configuration.yaml").write_text(
        "linked: !include linked.yaml\n", encoding="utf-8"
    )
    linked = tmp_path / "linked.yaml"
    linked.write_text("ordinary: safe\n", encoding="utf-8")
    outside = tmp_path.parent / f"{tmp_path.name}-race-target.yaml"
    outside.write_text("private: SDM_RACE_SYMLINK_SENTINEL", encoding="utf-8")
    real_open = os.open
    swapped = False

    def replace_before_open(file, flags, *args, **kwargs):
        nonlocal swapped
        if Path(file) == linked and not swapped:
            swapped = True
            linked.unlink()
            linked.symlink_to(outside)
        return real_open(file, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_before_open)
    try:
        result = discover_yaml_include_graph(tmp_path)
    finally:
        linked.unlink(missing_ok=True)
        outside.unlink(missing_ok=True)

    assert swapped is True
    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml"
    }
    assert any(
        item["reason"] == "included_file_changed_or_symlinked"
        for item in result["skipped"]
    )
    assert "SDM_RACE_SYMLINK_SENTINEL" not in str(result)
    assert outside.name not in str(result)


def test_read_error_for_included_file_is_reported_safely(
    tmp_path: Path, monkeypatch
) -> None:
    import os

    (tmp_path / "configuration.yaml").write_text(
        "next: !include child.yaml\n", encoding="utf-8"
    )
    (tmp_path / "child.yaml").write_text("value: safe\n", encoding="utf-8")
    real_read = os.read
    child_stat = (tmp_path / "child.yaml").stat()

    def fail_child_read(fd: int, size: int) -> bytes:
        stat = os.fstat(fd)
        if (stat.st_dev, stat.st_ino) == (child_stat.st_dev, child_stat.st_ino):
            raise PermissionError("private read failure detail")
        return real_read(fd, size)

    monkeypatch.setattr(os, "read", fail_child_read)
    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml"
    }
    assert any(
        item["reason"] == "included_file_unavailable"
        and item["path"] == "child.yaml"
        for item in result["errors"]
    )
    assert "private read failure detail" not in str(result)


def test_file_changed_during_bounded_read_is_not_inventoried(
    tmp_path: Path, monkeypatch
) -> None:
    import os

    (tmp_path / "configuration.yaml").write_text(
        "next: !include child.yaml\n", encoding="utf-8"
    )
    child = tmp_path / "child.yaml"
    child.write_text("value: original\n", encoding="utf-8")
    real_read = os.read
    child_stat = child.stat()
    child_identity = (child_stat.st_dev, child_stat.st_ino)
    changed = False

    def mutate_child_during_read(fd: int, size: int) -> bytes:
        nonlocal changed
        stat = os.fstat(fd)
        if (stat.st_dev, stat.st_ino) == child_identity and not changed:
            data = real_read(fd, size)
            with child.open("a", encoding="utf-8") as stream:
                stream.write("# changed during scan\n")
            changed = True
            return data
        return real_read(fd, size)

    monkeypatch.setattr(os, "read", mutate_child_during_read)
    result = discover_yaml_include_graph(tmp_path)

    assert changed is True
    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml"
    }
    assert any(
        item["reason"] == "included_file_changed_during_read"
        and item["path"] == "child.yaml"
        for item in result["skipped"]
    )
    assert "changed during scan" not in str(result)


def test_directory_include_skips_fifo_without_blocking(tmp_path: Path) -> None:
    import os

    (tmp_path / "configuration.yaml").write_text(
        "packages: !include_dir_named packages\n", encoding="utf-8"
    )
    packages = tmp_path / "packages"
    packages.mkdir()
    (packages / "regular.yaml").write_text("value: safe\n", encoding="utf-8")
    fifo = packages / "special.yaml"
    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO files are unavailable on this platform")
    try:
        os.mkfifo(fifo)
    except (OSError, NotImplementedError) as err:
        pytest.skip(f"FIFO creation unavailable: {type(err).__name__}")

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml",
        "packages/regular.yaml",
    }
    assert any(
        item["path"] == "packages/special.yaml"
        and item["reason"] == "included_file_not_regular"
        for item in result["skipped"]
    )


def test_include_file_size_limit_is_enforced(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "next: !include child.yaml\n", encoding="utf-8"
    )
    (tmp_path / "child.yaml").write_text("value: " + ("x" * 100), encoding="utf-8")

    result = discover_yaml_include_graph(tmp_path, max_file_size=32)

    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml"
    }
    assert any(
        item["path"] == "child.yaml"
        and item["reason"] == "maximum_file_size_exceeded"
        for item in result["errors"]
    )


def test_total_yaml_size_budget_is_enforced_during_read(tmp_path: Path) -> None:
    root_content = "next: !include child.yaml\n"
    child_content = "value: " + ("x" * 100)
    (tmp_path / "configuration.yaml").write_text(root_content, encoding="utf-8")
    (tmp_path / "child.yaml").write_text(child_content, encoding="utf-8")
    budget = len(root_content.encode("utf-8")) + 8

    result = discover_yaml_include_graph(tmp_path, max_total_size=budget)

    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml"
    }
    assert result["summary"]["total_bytes_read"] == len(root_content.encode("utf-8"))
    assert any(
        item["path"] == "child.yaml"
        and item["reason"] == "maximum_total_yaml_size_exceeded"
        for item in result["errors"]
    )


def test_directory_include_directory_count_limit_is_reported(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "packages: !include_dir_named packages\n", encoding="utf-8"
    )
    packages = tmp_path / "packages"
    nested = packages / "nested"
    nested.mkdir(parents=True)
    (packages / "top.yaml").write_text("value: top\n", encoding="utf-8")
    (nested / "deep.yaml").write_text("value: deep\n", encoding="utf-8")

    result = discover_yaml_include_graph(tmp_path, max_directories=1)

    assert result["scan_status"] == "partial"
    paths = {item["path"] for item in result["reachable_files"]}
    assert "configuration.yaml" in paths
    assert "packages/top.yaml" in paths
    assert "packages/nested/deep.yaml" not in paths
    assert any(
        item["reason"] == "maximum_include_directory_count_reached"
        for item in result["errors"]
    )


def test_directory_include_entry_count_limit_stops_enumeration(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "packages: !include_dir_named packages\n", encoding="utf-8"
    )
    packages = tmp_path / "packages"
    packages.mkdir()
    (packages / "one.yaml").write_text("value: one\n", encoding="utf-8")
    (packages / "two.yaml").write_text("value: two\n", encoding="utf-8")

    result = discover_yaml_include_graph(tmp_path, max_directory_entries=0)

    assert result["scan_status"] == "partial"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml"
    }
    assert any(
        item["reason"] == "maximum_include_directory_entry_count_reached"
        for item in result["errors"]
    )


def test_directory_replaced_by_symlink_during_scan_is_not_followed(
    tmp_path: Path, monkeypatch
) -> None:
    import os

    (tmp_path / "configuration.yaml").write_text(
        "packages: !include_dir_named packages\n", encoding="utf-8"
    )
    packages = tmp_path / "packages"
    packages.mkdir()
    (packages / "safe.yaml").write_text("value: safe\n", encoding="utf-8")
    outside = tmp_path.parent / f"{tmp_path.name}-outside-directory"
    outside.mkdir()
    (outside / "private.yaml").write_text(
        "private: SDM_OUTSIDE_DIRECTORY_SENTINEL\n", encoding="utf-8"
    )
    original = tmp_path / "packages-original"
    real_scandir = os.scandir
    swapped = False

    def replace_before_scandir(path):
        nonlocal swapped
        if isinstance(path, int):
            stat_result = os.fstat(path)
            packages_stat = packages.stat() if packages.exists() else None
            if (
                not swapped
                and packages_stat is not None
                and (stat_result.st_dev, stat_result.st_ino)
                == (packages_stat.st_dev, packages_stat.st_ino)
            ):
                packages.rename(original)
                packages.symlink_to(outside, target_is_directory=True)
                swapped = True
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", replace_before_scandir)
    try:
        result = discover_yaml_include_graph(tmp_path)
    finally:
        if packages.is_symlink():
            packages.unlink()
        if original.exists():
            original.rename(packages)
        (outside / "private.yaml").unlink(missing_ok=True)
        outside.rmdir()

    assert swapped is True
    assert result["scan_status"] == "partial"
    assert "SDM_OUTSIDE_DIRECTORY_SENTINEL" not in str(result)
    assert "private.yaml" not in str(result)
    assert any(
        item["reason"] == "include_directory_changed_during_scan"
        for item in result["skipped"]
    )



def test_yaml_parser_enforces_per_file_node_limit(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "one: 1\ntwo: 2\n", encoding="utf-8"
    )

    result = discover_yaml_include_graph(tmp_path, max_nodes_per_file=3)

    assert result["scan_status"] == "partial"
    assert result["summary"]["total_yaml_nodes"] == 3
    assert result["errors"] == [
        {
            "path": "configuration.yaml",
            "reason": "yaml_complexity_limit_exceeded",
        }
    ]


def test_yaml_parser_enforces_aggregate_node_limit_across_includes(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "next: !include child.yaml\n", encoding="utf-8"
    )
    (tmp_path / "child.yaml").write_text(
        "entity_id: light.child\n", encoding="utf-8"
    )

    result = discover_yaml_include_graph(
        tmp_path,
        max_nodes_per_file=10,
        max_total_nodes=4,
    )

    assert result["scan_status"] == "partial"
    assert result["summary"]["total_yaml_nodes"] == 4
    assert result["errors"] == [
        {
            "path": "child.yaml",
            "reason": "maximum_total_yaml_node_count_exceeded",
        }
    ]


def test_include_graph_iterative_traversal_handles_recursive_yaml_alias(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "loop: &loop\n"
        "  self: *loop\n"
        "  next: !include child.yaml\n",
        encoding="utf-8",
    )
    (tmp_path / "child.yaml").write_text("value: safe\n", encoding="utf-8")

    result = discover_yaml_include_graph(tmp_path)

    assert result["scan_status"] == "complete"
    assert {item["path"] for item in result["reachable_files"]} == {
        "configuration.yaml",
        "child.yaml",
    }


def test_reachable_file_count_limit_stops_following_includes(tmp_path: Path) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "next: !include child.yaml\n", encoding="utf-8"
    )
    (tmp_path / "child.yaml").write_text("entity_id: light.child\n", encoding="utf-8")

    result = discover_yaml_include_graph(tmp_path, max_files=1)

    assert result["scan_status"] == "partial"
    assert result["reachable_files"] == [
        {"path": "configuration.yaml", "status": "reachable_from_root"}
    ]
    assert result["summary"]["reachable_files"] == 1
    assert result["errors"] == [
        {"path": "child.yaml", "reason": "maximum_reachable_file_count_reached"}
    ]


def test_include_depth_limit_stops_nested_file_without_claiming_complete(
    tmp_path: Path,
) -> None:
    (tmp_path / "configuration.yaml").write_text(
        "next: !include child.yaml\n", encoding="utf-8"
    )
    (tmp_path / "child.yaml").write_text("entity_id: light.child\n", encoding="utf-8")

    result = discover_yaml_include_graph(tmp_path, max_depth=0)

    assert result["scan_status"] == "partial"
    assert result["reachable_files"] == [
        {"path": "configuration.yaml", "status": "reachable_from_root"}
    ]
    assert result["errors"] == [
        {"path": "child.yaml", "reason": "maximum_include_depth_exceeded"}
    ]
