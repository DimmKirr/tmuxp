"""Test workspace freezing functionality for tmuxp."""

from __future__ import annotations

import contextlib
import io
import pathlib
import typing as t

import pytest

from tmuxp import cli
from tmuxp._internal.config_reader import ConfigReader

if t.TYPE_CHECKING:
    from libtmux.server import Server


class FreezeTestFixture(t.NamedTuple):
    """Test fixture for tmuxp freeze command tests."""

    test_id: str
    cli_args: list[str]
    inputs: list[str]


class FreezeOverwriteTestFixture(t.NamedTuple):
    """Test fixture for tmuxp freeze overwrite command tests."""

    test_id: str
    cli_args: list[str]
    inputs: list[str]


FREEZE_TEST_FIXTURES: list[FreezeTestFixture] = [
    FreezeTestFixture(
        test_id="freeze_named_session",
        cli_args=["freeze", "myfrozensession"],
        inputs=["y\n", "./la.yaml\n", "y\n"],
    ),
    FreezeTestFixture(
        test_id="freeze_named_session_exists",
        cli_args=["freeze", "myfrozensession"],
        inputs=["y\n", "./exists.yaml\n", "./la.yaml\n", "y\n"],
    ),
    FreezeTestFixture(
        test_id="freeze_current_session",
        cli_args=["freeze"],
        inputs=["y\n", "./la.yaml\n", "y\n"],
    ),
    FreezeTestFixture(
        test_id="freeze_current_session_exists",
        cli_args=["freeze"],
        inputs=["y\n", "./exists.yaml\n", "./la.yaml\n", "y\n"],
    ),
]


FREEZE_OVERWRITE_TEST_FIXTURES: list[FreezeOverwriteTestFixture] = [
    FreezeOverwriteTestFixture(
        test_id="force_overwrite_named_session",
        cli_args=["freeze", "mysession", "--force"],
        inputs=["\n", "\n", "y\n", "./exists.yaml\n", "y\n"],
    ),
    FreezeOverwriteTestFixture(
        test_id="force_overwrite_current_session",
        cli_args=["freeze", "--force"],
        inputs=["\n", "\n", "y\n", "./exists.yaml\n", "y\n"],
    ),
]


@pytest.mark.parametrize(
    list(FreezeTestFixture._fields),
    FREEZE_TEST_FIXTURES,
    ids=[test.test_id for test in FREEZE_TEST_FIXTURES],
)
def test_freeze(
    server: Server,
    test_id: str,
    cli_args: list[str],
    inputs: list[str],
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Parametrized test for freezing a tmux session to a tmuxp config file."""
    monkeypatch.setenv("HOME", str(tmp_path))
    exists_yaml = tmp_path / "exists.yaml"
    exists_yaml.touch()

    server.new_session(session_name="myfirstsession")
    server.new_session(session_name="myfrozensession")

    # Assign an active pane to the session
    second_session = server.sessions[1]
    first_pane_on_second_session_id = second_session.windows[0].panes[0].pane_id
    assert first_pane_on_second_session_id
    monkeypatch.setenv("TMUX_PANE", first_pane_on_second_session_id)

    monkeypatch.chdir(tmp_path)
    # Use tmux server (socket name) used in the test
    assert server.socket_name is not None
    cli_args = [*cli_args, "-L", server.socket_name]

    monkeypatch.setattr("sys.stdin", io.StringIO("".join(inputs)))
    with contextlib.suppress(SystemExit):
        cli.cli(cli_args)

    yaml_config_path = tmp_path / "la.yaml"
    assert yaml_config_path.exists()

    yaml_config = yaml_config_path.open().read()
    frozen_config = ConfigReader._load(fmt="yaml", content=yaml_config)

    assert frozen_config["session_name"] == "myfrozensession"


@pytest.mark.parametrize(
    list(FreezeOverwriteTestFixture._fields),
    FREEZE_OVERWRITE_TEST_FIXTURES,
    ids=[test.test_id for test in FREEZE_OVERWRITE_TEST_FIXTURES],
)
def test_freeze_overwrite(
    server: Server,
    test_id: str,
    cli_args: list[str],
    inputs: list[str],
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test overwrite prompt when freezing a tmuxp configuration file."""
    monkeypatch.setenv("HOME", str(tmp_path))
    exists_yaml = tmp_path / "exists.yaml"
    exists_yaml.touch()

    server.new_session(session_name="mysession")

    monkeypatch.chdir(tmp_path)
    # Use tmux server (socket name) used in the test
    assert server.socket_name is not None
    cli_args = [*cli_args, "-L", server.socket_name]

    monkeypatch.setattr("sys.stdin", io.StringIO("".join(inputs)))
    with contextlib.suppress(SystemExit):
        cli.cli(cli_args)

    yaml_config_path = tmp_path / "exists.yaml"
    assert yaml_config_path.exists()


# ---------------------------------------------------------------------------
# freeze --all tests
# ---------------------------------------------------------------------------


class FreezeAllTestFixture(t.NamedTuple):
    """Data carrier for --all freeze test parametrization."""

    test_id: str
    session_names: list[str]
    cli_args: list[str]
    expected_session_names: list[str]


FREEZE_ALL_TEST_FIXTURES: list[FreezeAllTestFixture] = [
    FreezeAllTestFixture(
        test_id="freeze_all_default_dir",
        session_names=["alpha", "beta", "gamma"],
        cli_args=["freeze", "--all", "-y"],
        expected_session_names=["alpha", "beta", "gamma"],
    ),
    FreezeAllTestFixture(
        test_id="freeze_all_save_to_dir",
        session_names=["alpha", "beta"],
        cli_args=["freeze", "--all", "-y"],
        expected_session_names=["alpha", "beta"],
    ),
    FreezeAllTestFixture(
        test_id="freeze_all_quiet",
        session_names=["alpha", "beta"],
        cli_args=["freeze", "--all", "-y", "-q"],
        expected_session_names=["alpha", "beta"],
    ),
]


@pytest.mark.parametrize(
    list(FreezeAllTestFixture._fields),
    FREEZE_ALL_TEST_FIXTURES,
    ids=[f.test_id for f in FREEZE_ALL_TEST_FIXTURES],
)
def test_freeze_all(
    server: Server,
    test_id: str,
    session_names: list[str],
    cli_args: list[str],
    expected_session_names: list[str],
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test --all flag freezes every active session to the default config dir."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    assert server.socket_name is not None

    for name in session_names:
        server.new_session(session_name=name)

    full_args = [*cli_args, "-L", server.socket_name]
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with contextlib.suppress(SystemExit):
        cli.cli(full_args)

    tmuxp_dir = tmp_path / ".tmuxp"
    for name in expected_session_names:
        yaml_path = tmuxp_dir / f"{name}.yaml"
        assert yaml_path.exists(), f"Expected {yaml_path} to exist"
        content = yaml_path.read_text()
        frozen = ConfigReader._load(fmt="yaml", content=content)
        assert frozen["session_name"] == name


def test_freeze_all_save_to_dir(
    server: Server,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test --all with --save-to <dir> writes all files into that directory."""
    monkeypatch.setenv("HOME", str(tmp_path))
    assert server.socket_name is not None

    for name in ["alpha", "beta"]:
        server.new_session(session_name=name)

    out_dir = tmp_path / "output"
    out_dir.mkdir()

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with contextlib.suppress(SystemExit):
        cli.cli(["freeze", "--all", "-y", "-o", str(out_dir), "-L", server.socket_name])

    for name in ["alpha", "beta"]:
        yaml_path = out_dir / f"{name}.yaml"
        assert yaml_path.exists(), f"Expected {yaml_path} to exist"
        frozen = ConfigReader._load(fmt="yaml", content=yaml_path.read_text())
        assert frozen["session_name"] == name


def test_freeze_all_force_overwrites(
    server: Server,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test --all --force overwrites existing files without prompting."""
    monkeypatch.setenv("HOME", str(tmp_path))
    assert server.socket_name is not None

    server.new_session(session_name="alpha")

    tmuxp_dir = tmp_path / ".tmuxp"
    tmuxp_dir.mkdir(parents=True, exist_ok=True)
    existing = tmuxp_dir / "alpha.yaml"
    existing.write_text("old content")

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with contextlib.suppress(SystemExit):
        cli.cli(["freeze", "--all", "-y", "--force", "-L", server.socket_name])

    content = existing.read_text()
    assert content != "old content", "Expected file to be overwritten"
    frozen = ConfigReader._load(fmt="yaml", content=content)
    assert frozen["session_name"] == "alpha"


def test_freeze_all_skip_existing_without_force(
    server: Server,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Test --all without --force skips sessions whose output file already exists."""
    monkeypatch.setenv("HOME", str(tmp_path))
    assert server.socket_name is not None

    server.new_session(session_name="alpha")

    tmuxp_dir = tmp_path / ".tmuxp"
    tmuxp_dir.mkdir(parents=True, exist_ok=True)
    existing = tmuxp_dir / "alpha.yaml"
    existing.write_text("old content")

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with contextlib.suppress(SystemExit):
        cli.cli(["freeze", "--all", "-y", "-L", server.socket_name])

    assert existing.read_text() == "old content", "Expected file to remain unchanged"
    captured = capsys.readouterr()
    assert "skip" in captured.out.lower() or "exist" in captured.out.lower()


def test_freeze_all_and_session_name_are_mutually_exclusive(
    server: Server,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test --all combined with a positional session_name raises SystemExit."""
    monkeypatch.setenv("HOME", str(tmp_path))
    assert server.socket_name is not None

    server.new_session(session_name="alpha")

    with pytest.raises(SystemExit):
        cli.cli(["freeze", "--all", "alpha", "-L", server.socket_name])


def test_freeze_all_save_to_file_raises_error(
    server: Server,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test --all with --save-to pointing to a file (not dir) raises SystemExit."""
    monkeypatch.setenv("HOME", str(tmp_path))
    assert server.socket_name is not None

    server.new_session(session_name="alpha")

    file_path = tmp_path / "output.yaml"
    file_path.touch()

    with pytest.raises(SystemExit):
        cli.cli(
            ["freeze", "--all", "-y", "-o", str(file_path), "-L", server.socket_name],
        )
