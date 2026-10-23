"""Entry points: no argument starts the bot, "cli" starts the command-line mode."""
import sys


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "cli":
        from .cli import main as cli_main
        return cli_main()
    from .bot import main as bot_main
    return bot_main()


sys.exit(main())
