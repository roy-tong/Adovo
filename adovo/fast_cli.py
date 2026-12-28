"""Light console entry for help and version probes."""
import sys


def _resolve_version() -> str:
    try:
        from importlib.metadata import version as _pv
        return _pv("adovo")
    except Exception:
        from adovo import __version__ as _v
        return _v


_VERSION = "adovo " + _resolve_version() + "\n"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--version"]:
        print(_VERSION, end="")
        return 0
    if not args or args in (["--help"], ["-h"], ["help"]):
        from adovo.cli_grammar import render_top_help

        print(render_top_help(), end="")
        return 0
    from adovo import cli as full_cli
    return full_cli.main(args)


if __name__ == "__main__":
    raise SystemExit(main())
