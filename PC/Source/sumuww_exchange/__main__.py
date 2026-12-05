import argparse
import json
from pathlib import Path
import sys
import time

from . import __version__
from .service import NodeClient, Exchange, IntegrationError, integer


def load_json(path):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise IntegrationError("Duplicate JSON key")
            result[key] = value
        return result
    with Path(path).open("rb") as stream:
        raw = stream.read(16_000_001)
    if len(raw) > 16_000_000:
        raise IntegrationError("JSON file exceeds 16 MB")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs,
                      parse_constant=lambda value: (_ for _ in ()).throw(IntegrationError("Invalid JSON number")))


def main(argv=None):
    parser = argparse.ArgumentParser(description="SUMUWW exchange deposits and external-signature withdrawals")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--output", type=Path, help="Write JSON to a new file; existing files are never overwritten")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    health = commands.add_parser("health")
    register = commands.add_parser("register")
    register.add_argument("--account", required=True)
    register.add_argument("--address", required=True)
    register.add_argument("--birthday", type=int, default=1)
    for name in ("sync", "run"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--max-blocks", type=int, default=250)
        if name == "run":
            cmd.add_argument("--interval", type=int, default=10)
    events = commands.add_parser("events")
    events.add_argument("--after", type=int, default=0)
    events.add_argument("--limit", type=int, default=100)
    resume = commands.add_parser("resume")
    resume.add_argument("--epoch", type=int, required=True)
    resume.add_argument("--acknowledged-event", type=int, required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--request-id", required=True)
    prepare.add_argument("--source", required=True)
    prepare.add_argument("--recipient", required=True)
    prepare.add_argument("--amount-units", type=int, required=True)
    prepare.add_argument("--fee-rate", type=int, required=True, help="Integer yugeon per virtual byte")
    prepare.add_argument("--max-fee-units", type=int, required=True)
    prepare.add_argument("--change-min-units", type=int, default=1)
    prepare.add_argument("--change-address", help="Exchange-controlled change address (defaults to the source)")
    for name in ("withdrawal", "attach", "broadcast", "refresh"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--request-id", required=True)
        if name == "attach":
            cmd.add_argument("--signatures-file", type=Path, required=True)
    backup = commands.add_parser("backup")
    backup.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args(argv)
    service = None
    try:
        config = load_json(args.config)
        required = {"network", "rpc_url", "rpc_token_file", "database", "confirmations"}
        if not isinstance(config, dict) or set(config) != required or config["network"] not in ("sumuww", "regtest"):
            raise IntegrationError("Config must contain network, rpc_url, rpc_token_file, database, confirmations")
        base = args.config.resolve().parent
        client = NodeClient(config["rpc_url"], base / config["rpc_token_file"])
        service = Exchange(base / config["database"], client, network=config["network"], confirmations=config["confirmations"])
        if args.command == "status":
            result = service.status()
        elif args.command == "health":
            info = service.snapshot()
            result = dict(service.status(), node_height=info["height"], node_tip=info["tip"], node_ready=service.ready(info))
        elif args.command == "register":
            result = service.register(args.account, args.address, args.birthday)
        elif args.command == "sync":
            result = service.sync(args.max_blocks)
        elif args.command == "run":
            if args.output:
                raise IntegrationError("Continuous output uses stdout, not --output")
            integer(args.interval, 1, 3600)
            while True:
                try:
                    result = service.sync(args.max_blocks)
                    print(json.dumps(result), flush=True)
                    # Catch up without sleeping between successful historical batches.
                    if not result["caught_up"]:
                        continue
                except (ValueError, OSError) as error:
                    print(json.dumps(dict(error=type(error).__name__, message=str(error))), file=sys.stderr, flush=True)
                time.sleep(args.interval)
        elif args.command == "events":
            result = service.events(args.after, args.limit)
        elif args.command == "resume":
            result = service.resume(args.epoch, args.acknowledged_event)
        elif args.command == "prepare":
            result = service.prepare(args.request_id, args.source, args.recipient, args.amount_units,
                                     fee_rate=args.fee_rate, max_fee_units=args.max_fee_units,
                                     change_min_units=args.change_min_units, change_address=args.change_address)
        elif args.command == "attach":
            result = service.attach(args.request_id, load_json(args.signatures_file))
        elif args.command == "backup":
            result = service.backup(args.destination)
        else:
            result = getattr(service, args.command)(args.request_id)
        text = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(text)
        else:
            print(text, end="")
        return 0
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json.dumps(dict(error=type(error).__name__, message=str(error))), file=sys.stderr)
        return 2
    finally:
        if service is not None:
            service.close()


if __name__ == "__main__":
    raise SystemExit(main())
