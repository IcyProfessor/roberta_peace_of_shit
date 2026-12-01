"""Inspect handoff delivery state without sending Telegram messages.

This entrypoint is deliberately read-only. Delivery retries belong to the
running transport and require a separately supplied synthetic test route; the
CLI never reads or prints credentials, session paths, or transcript contents.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.storage.sqlite_store import SQLiteStore


def _parser():
    parser = argparse.ArgumentParser(description='Inspect persisted EdPalm handoff delivery state')
    parser.add_argument('--database', default='./data/edpalm.sqlite3', help='SQLite database path')
    parser.add_argument('--chat-id', type=int, required=True)
    parser.add_argument('--handoff-key')
    parser.add_argument('--json', action='store_true', dest='as_json')
    parser.add_argument(
        '--confirm-test-route',
        action='store_true',
        help='Reserved for a separately wired synthetic route; never enables live Telegram delivery',
    )
    return parser


def inspect_handoffs(store, chat_id, handoff_key=None):
    sql = 'SELECT handoff_key,status,card_status,file_status,transcript_path,source_message_ids,updated_at FROM handoffs WHERE chat_id=?'
    args = [chat_id]
    if handoff_key:
        sql += ' AND handoff_key=?'
        args.append(handoff_key)
    sql += ' ORDER BY id'
    return store.rows(sql, args)


def main(argv=None):
    args = _parser().parse_args(argv)
    # This command has no delivery implementation by design. Keep the flag
    # visible for operator workflows, but never turn it into a live route.
    if args.confirm_test_route:
        raise SystemExit('--confirm-test-route is reserved; use the synthetic test harness, not this CLI')
    store = SQLiteStore(args.database)
    try:
        rows = inspect_handoffs(store, args.chat_id, args.handoff_key)
        if args.as_json:
            print(json.dumps(rows, ensure_ascii=False))
        else:
            for row in rows:
                print(
                    f"{row['handoff_key'][:12]} status={row['status']} "
                    f"card={row['card_status']} file={row['file_status']} "
                    f"source_ids={row['source_message_ids'] or '[]'}"
                )
            if not rows:
                print('no handoffs')
    finally:
        store.close()


if __name__ == '__main__':
    main()
