"""CLI for ``tmuxp freeze`` subcommand."""

from __future__ import annotations

import argparse
import locale
import os
import pathlib
import sys
import typing as t

from libtmux.server import Server

from tmuxp import exc, util
from tmuxp._internal.config_reader import ConfigReader
from tmuxp._internal.private_path import PrivatePath
from tmuxp.exc import TmuxpException
from tmuxp.workspace import freezer
from tmuxp.workspace.finders import get_workspace_dir

from ._colors import ColorMode, Colors, build_description, get_color_mode
from .utils import prompt, prompt_choices, prompt_yes_no

FREEZE_DESCRIPTION = build_description(
    """
    Freeze a live tmux session to a tmuxp workspace file.
    """,
    (
        (
            None,
            [
                "tmuxp freeze mysession",
                "tmuxp freeze mysession -o session.yaml",
                "tmuxp freeze -f json mysession",
                "tmuxp freeze -y mysession",
                "tmuxp freeze --all",
                "tmuxp freeze --all -o ~/.config/tmuxp/",
                "tmuxp freeze --all -y",
            ],
        ),
    ),
)

if t.TYPE_CHECKING:
    from typing import TypeGuard

    from libtmux.session import Session

    CLIColorModeLiteral: t.TypeAlias = t.Literal["auto", "always", "never"]
    CLIOutputFormatLiteral: t.TypeAlias = t.Literal["yaml", "json"]


class CLIFreezeNamespace(argparse.Namespace):
    """Typed :class:`argparse.Namespace` for tmuxp freeze command."""

    color: CLIColorModeLiteral
    session_name: str
    socket_name: str | None
    socket_path: str | None
    workspace_format: CLIOutputFormatLiteral | None
    save_to: pathlib.Path | None
    answer_yes: bool | None
    quiet: bool | None
    force: bool | None
    all: bool


def create_freeze_subparser(
    parser: argparse.ArgumentParser,
) -> argparse.ArgumentParser:
    """Augment :class:`argparse.ArgumentParser` with ``freeze`` subcommand."""
    parser.add_argument(
        dest="session_name",
        metavar="session-name",
        nargs="?",
        action="store",
    )
    parser.add_argument(
        "-S",
        dest="socket_path",
        metavar="socket-path",
        help="pass-through for tmux -S",
    )
    parser.add_argument(
        "-L",
        dest="socket_name",
        metavar="socket-name",
        help="pass-through for tmux -L",
    )
    parser.add_argument(
        "-f",
        "--workspace-format",
        choices=["yaml", "json"],
        help="format to save in",
    )
    parser.add_argument(
        "-o",
        "--save-to",
        metavar="output-path",
        type=pathlib.Path,
        help="file to save to",
    )
    parser.add_argument(
        "--yes",
        "-y",
        dest="answer_yes",
        action="store_true",
        help="always answer yes",
    )
    parser.add_argument(
        "--quiet",
        "-q",
        dest="quiet",
        action="store_true",
        help="don't prompt for confirmation",
    )
    parser.add_argument(
        "--force",
        dest="force",
        action="store_true",
        help="overwrite the workspace file",
    )
    parser.add_argument(
        "--all",
        "-a",
        dest="all",
        action="store_true",
        default=False,
        help="freeze all active tmux sessions",
    )

    return parser


_VALID_WORKSPACE_FORMATS: list[CLIOutputFormatLiteral] = ["json", "yaml"]


def _is_valid_workspace_format(val: str | None) -> TypeGuard[CLIOutputFormatLiteral]:
    return val in _VALID_WORKSPACE_FORMATS


def _format_from_suffix(path: pathlib.Path) -> CLIOutputFormatLiteral | None:
    suffix = path.suffix.lower().lstrip(".")
    if _is_valid_workspace_format(suffix):
        return suffix
    return None


def _compute_dest(session_name: str, args: CLIFreezeNamespace) -> pathlib.Path:
    """Return the output path for a session in ``--all`` mode.

    Parameters
    ----------
    session_name : str
        Name of the tmux session to freeze.
    args : CLIFreezeNamespace
        Parsed CLI arguments.

    Returns
    -------
    pathlib.Path
        Destination file path: ``{save_to}/{session_name}.{fmt}`` when
        ``--save-to`` is a directory, or
        ``{workspace_dir}/{session_name}.{fmt}`` otherwise.

    Examples
    --------
    >>> import argparse
    >>> from tmuxp.cli.freeze import CLIFreezeNamespace, _compute_dest
    >>> args = CLIFreezeNamespace(workspace_format=None, save_to=None)
    >>> dest = _compute_dest("mysession", args)
    >>> dest.name
    'mysession.yaml'
    """
    fmt = args.workspace_format or "yaml"
    if args.save_to is not None:
        return args.save_to / f"{session_name}.{fmt}"
    return pathlib.Path(get_workspace_dir()) / f"{session_name}.{fmt}"


def _freeze_session(
    session: Session,
    dest: pathlib.Path,
    workspace_format: CLIOutputFormatLiteral,
    args: CLIFreezeNamespace,
    colors: Colors,
) -> None:
    """Freeze a single tmux session to a pre-computed destination path.

    The caller is responsible for resolving ``dest`` and ``workspace_format``
    before calling this helper. This function never prompts interactively.

    Parameters
    ----------
    session : Session
        The libtmux session to freeze.
    dest : pathlib.Path
        Fully-resolved output file path. Must not be ``None``.
    workspace_format : CLIOutputFormatLiteral
        Output format: ``"yaml"`` or ``"json"``.
    args : CLIFreezeNamespace
        Parsed CLI arguments (uses ``quiet``).
    colors : Colors
        Color helper for terminal output.

    Examples
    --------
    >>> import argparse
    >>> from tmuxp.cli._colors import ColorMode, Colors
    >>> from tmuxp.cli.freeze import CLIFreezeNamespace, _freeze_session
    >>> from tmuxp._internal.config_reader import ConfigReader
    >>> args = CLIFreezeNamespace(
    ...     workspace_format="yaml", quiet=True, force=False, answer_yes=True
    ... )
    >>> colors = Colors(ColorMode.NEVER)
    >>> dest = tmp_path / "frozen.yaml"
    >>> _freeze_session(session, dest, "yaml", args, colors)
    >>> dest.exists()
    True
    >>> frozen = ConfigReader._load(fmt="yaml", content=dest.read_text())
    >>> frozen["session_name"] == session.name
    True
    """
    frozen_workspace = freezer.freeze(session)
    workspace_dict = freezer.inline(frozen_workspace)
    configparser = ConfigReader(workspace_dict)

    if workspace_format == "yaml":
        content = configparser.dump(
            fmt="yaml",
            indent=2,
            default_flow_style=False,
            safe=True,
        )
    else:
        content = configparser.dump(fmt="json", indent=2)

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding=locale.getpreferredencoding(False))


def _freeze_all(
    sessions: list[Session],
    args: CLIFreezeNamespace,
    colors: Colors,
    color_mode: ColorMode,
) -> None:
    """Freeze every session in ``sessions`` without interactive prompts per session.

    Parameters
    ----------
    sessions : list[Session]
        Active tmux sessions to freeze.
    args : CLIFreezeNamespace
        Parsed CLI arguments.
    colors : Colors
        Color helper for terminal output.
    color_mode : ColorMode
        Color mode for prompts.
    """
    session_dests = [(s, _compute_dest(s.name or "", args)) for s in sessions]

    if not args.answer_yes:
        if not args.quiet:
            print(  # NOQA: T201 RUF100
                colors.heading(f"Freezing {len(sessions)} sessions:"),
            )
            for s, dest in session_dests:
                print(  # NOQA: T201 RUF100
                    "  " + colors.highlight(s.name or "") + "  " + colors.info(str(dest)),
                )
        if not prompt_yes_no("Freeze all sessions?", color_mode=color_mode):
            sys.exit()

    for session, dest in session_dests:
        if not args.force and dest.exists():
            print(  # NOQA: T201 RUF100
                colors.warning(
                    f"{PrivatePath(dest)} already exists, skipping"
                    " (use --force to overwrite)",
                ),
            )
            continue
        try:
            workspace_format = (
                args.workspace_format or _format_from_suffix(dest) or "yaml"
            )
            _freeze_session(session, dest, workspace_format, args, colors)
            if not args.quiet:
                print(  # NOQA: T201 RUF100
                    colors.success("Saved ")
                    + colors.highlight(session.name or "")
                    + " → "
                    + colors.info(str(PrivatePath(dest))),
                )
        except Exception as e:
            print(colors.error(f"Failed to freeze {session.name}: {e}"))  # NOQA: T201 RUF100


def command_freeze(
    args: CLIFreezeNamespace,
    parser: argparse.ArgumentParser | None = None,
) -> None:
    """Entrypoint for ``tmuxp freeze``, snapshot a tmux session into a tmuxp workspace.

    If SESSION_NAME is provided, snapshot that session. Otherwise, use the current
    session. Pass ``--all`` to freeze every active session at once.
    """
    if args.all and args.session_name:
        msg = "--all is incompatible with a positional session-name argument"
        if parser is not None:
            parser.error(msg)
        else:
            raise SystemExit(msg)

    if args.all and args.save_to is not None and not args.save_to.is_dir():
        msg = "--all requires --save-to to be a directory, not a file path"
        if parser is not None:
            parser.error(msg)
        else:
            raise SystemExit(msg)

    color_mode = get_color_mode(args.color)
    colors = Colors(color_mode)

    server = Server(socket_name=args.socket_name, socket_path=args.socket_path)

    if args.all:
        sessions = list(server.sessions)
        _freeze_all(sessions, args, colors, color_mode)
        return

    try:
        if args.session_name:
            session = server.sessions.get(session_name=args.session_name, default=None)
        else:
            session = util.get_session(server)

        if not session:
            raise exc.SessionNotFound
    except TmuxpException as e:
        print(colors.error(str(e)))  # NOQA: T201 RUF100
        return

    frozen_workspace = freezer.freeze(session)
    workspace = freezer.inline(frozen_workspace)
    configparser = ConfigReader(workspace)

    if not args.quiet:
        print(  # NOQA: T201 RUF100
            colors.format_separator(63)
            + "\n"
            + colors.muted("Freeze does its best to snapshot live tmux sessions.")
            + "\n",
        )
    if not (
        args.answer_yes
        or prompt_yes_no(
            "The new workspace will require adjusting afterwards. Save workspace file?",
            color_mode=color_mode,
        )
    ):
        if not args.quiet:
            print(  # NOQA: T201 RUF100
                colors.muted("tmuxp has examples in JSON and YAML format at ")
                + colors.info("<http://tmuxp.git-pull.com/examples.html>")
                + "\n"
                + colors.muted("View tmuxp docs at ")
                + colors.info("<http://tmuxp.git-pull.com/>")
                + ".",
            )
        sys.exit()

    dest_str: str | None = str(args.save_to) if args.save_to else None
    while not dest_str:
        save_to = os.path.abspath(
            os.path.join(
                get_workspace_dir(),
                "{}.{}".format(
                    frozen_workspace.get("session_name"),
                    args.workspace_format or "yaml",
                ),
            ),
        )
        dest_prompt = prompt(
            f"Save to: {PrivatePath(save_to)}",
            default=save_to,
            color_mode=color_mode,
        )
        if not args.force and os.path.exists(dest_prompt):
            print(  # NOQA: T201 RUF100
                colors.warning(f"{PrivatePath(dest_prompt)} exists.")
                + " "
                + colors.muted("Pick a new filename."),
            )
            continue

        dest_str = dest_prompt
    dest_str = os.path.abspath(os.path.relpath(os.path.expanduser(dest_str)))
    workspace_format = args.workspace_format

    if not _is_valid_workspace_format(workspace_format):
        workspace_format = _format_from_suffix(pathlib.Path(dest_str))
        if not _is_valid_workspace_format(workspace_format):
            workspace_format_ = prompt_choices(
                "Couldn't ascertain one of [{}] from file name. Convert to".format(
                    ", ".join(_VALID_WORKSPACE_FORMATS),
                ),
                choices=t.cast("list[str]", _VALID_WORKSPACE_FORMATS),
                default="yaml",
                color_mode=color_mode,
            )
            assert _is_valid_workspace_format(workspace_format_)
            workspace_format = workspace_format_

    assert _is_valid_workspace_format(workspace_format)

    if workspace_format == "yaml":
        workspace = configparser.dump(
            fmt="yaml",
            indent=2,
            default_flow_style=False,
            safe=True,
        )
    elif workspace_format == "json":
        workspace = configparser.dump(fmt="json", indent=2)

    if args.answer_yes or prompt_yes_no(
        f"Save to {PrivatePath(dest_str)}?",
        color_mode=color_mode,
    ):
        destdir = os.path.dirname(dest_str)
        if not os.path.isdir(destdir):
            os.makedirs(destdir)
        pathlib.Path(dest_str).write_text(
            workspace,
            encoding=locale.getpreferredencoding(False),
        )

        if not args.quiet:
            print(  # NOQA: T201 RUF100
                colors.success("Saved to ")
                + colors.info(str(PrivatePath(dest_str)))
                + ".",
            )
